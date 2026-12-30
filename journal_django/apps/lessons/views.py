"""
Тонкие APIView для /api/admin/lessons.

Зеркалит Express routes/admin/lessons.js:
  GET    /api/admin/lessons                                   → список {rows,total,page,page_size}
  GET    /api/admin/lessons/:id                               → полный урок | 404
  POST   /api/admin/lessons                                   → 201 (полный урок)
  PATCH  /api/admin/lessons/:id                               → 200 | 404
  DELETE /api/admin/lessons/:id                               → 204 | 404
  PATCH  /api/admin/lessons/:lessonId/attendance/:studentId   → 200 {ok:true} | 404
  GET/PUT /api/admin/lessons/record-url-rule                  → правило ссылки на запись
          (свои права — ReadStaffWriteSuperAdmin, см. RecordUrlRuleView)

Права (ReadStaffWriteAdmin): GET — manager/admin/superadmin; POST/PATCH/DELETE
и toggle посещаемости — только admin/superadmin (manager — read-only).
Зарплата за урок (payroll: вложенный объект в detail, плоские поля payroll_id/
total_students/present_count/payment/penalty в списке) видна ТОЛЬКО superadmin —
вырезается из GET-ответов для остальных ролей (_strip_payroll_for_role).

Сортировка: тихий fallback на default (как Express paginate()), без 400.
Back-compat: top-level query group_id/teacher_id/date_from/date_to мержатся
в filters, если соответствующий filter[*] не передан (зеркало lessons.js:18-21).
"""
from __future__ import annotations

import hashlib
import json

from django.db import transaction
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import ReadStaffWriteAdmin, ReadStaffWriteSuperAdmin
from apps.lessons.models import Lesson
from apps.payroll import repository as payroll_repository
from apps.payroll.models import Payroll
from apps.payroll.recalc import preview_lesson
from apps.lessons import services
from apps.lessons.history import list_lesson_history
from apps.lessons.exceptions import (
    AttendanceCompensatedElsewhere, AttendanceHasScheduledMakeup, AttendanceLockedByTransfer,
    CoursePositionVanished,
    LessonAlreadyRecorded, LessonHasMakeupResolutions, LessonWithoutPresentStudents,
    SystemLessonProtected, UnpaidAttendanceBlocked,
)
from apps.lessons.record_url_rule import replace_rule, rule_payload
from apps.lessons.serializers import (
    AttendanceUpdateSerializer, JournalSaveSerializer,
    LessonCreateSerializer,
    LessonUpdateSerializer,
    RecordUrlRuleInputSerializer,
    UnpaidSkipUpdateSerializer,
)

_DEFAULT_SORT_BY = 'lesson_date'
_DEFAULT_SORT_DIR = 'desc'
_DEFAULT_PAGE_SIZE = 50
_MAX_PAGE_SIZE = 500

# Машиночитаемый код конфликта — тот же, что у teacher SPA
# (apps.teacher_spa.views.LESSON_ALREADY_RECORDED): урок за это занятие уже записан.
LESSON_ALREADY_RECORDED = 'lesson_already_recorded'

# У ученика нет оплаченных уроков. Код нужен фронту, чтобы отличить этот отказ от
# прочих 400 и поднять суперадмину модалку «записать в долг» вместо красной
# ошибки (обычная запись остаётся заблокированной для всех остальных ролей).
UNPAID_ATTENDANCE_BLOCKED = 'unpaid_attendance_blocked'


def _reject_debt_override(request: Request, data: dict):
    """
    Проверка права на `allow_debt` («записать, невзирая на долг»).

    Возвращает Response 403, если флаг передан кем-то кроме superadmin, иначе
    None. Право проверяется ЗДЕСЬ, а не в permission_classes: вьюхи открыты
    admin'у на запись (ReadStaffWriteAdmin), сужается только эта возможность.

    Молча игнорировать чужой флаг нельзя — клиент решил бы, что занятие записано
    в долг, тогда как сервер его отверг бы по балансу с другой формулировкой.
    """
    if not data.get('allow_debt'):
        return None
    if getattr(request.user, 'role', None) != 'superadmin':
        return Response(
            {'error': 'Записать занятие в долг может только суперадмин'},
            status=status.HTTP_403_FORBIDDEN,
        )
    return None


def _parse_list_params(request: Request) -> dict:
    """
    Извлечь параметры пагинации/фильтров из query string.

    Зеркалит parsePaginationRequest() (services/pagination.js) + back-compat merge
    top-level фильтров из routes/admin/lessons.js.
    sort_by/sort_dir НЕ валидируются здесь — fallback делает repository (как Express).
    """
    qp = request.query_params

    # Зеркалим JS-семантику Number(x) || default (0/NaN — falsy → default),
    # см. parsePaginationRequest (services/pagination.js:49-52).
    try:
        page = max(1, int(qp.get('page') or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        raw_page_size = int(qp.get('page_size') or 0)
    except (TypeError, ValueError):
        raw_page_size = 0
    page_size = min(_MAX_PAGE_SIZE, max(1, raw_page_size or _DEFAULT_PAGE_SIZE))

    sort_by = qp.get('sort_by') or _DEFAULT_SORT_BY
    sort_dir = qp.get('sort_dir')
    if sort_dir not in ('asc', 'desc'):
        sort_dir = _DEFAULT_SORT_DIR

    # filter[key]=value
    filters: dict = {}
    for key, value in qp.items():
        if key.startswith('filter[') and key.endswith(']'):
            filters[key[7:-1]] = value

    # Back-compat: top-level фильтры (lessons.js:18-21), filter[*] имеет приоритет.
    if qp.get('group_id') and 'group_id' not in filters:
        filters['group_id'] = qp['group_id']
    if qp.get('teacher_id') and 'teacher_id' not in filters:
        filters['teacher_id'] = qp['teacher_id']
    if qp.get('date_from') and 'lesson_date_from' not in filters:
        filters['lesson_date_from'] = qp['date_from']
    if qp.get('date_to') and 'lesson_date_to' not in filters:
        filters['lesson_date_to'] = qp['date_to']

    return {
        'page': page,
        'page_size': page_size,
        'sort_by': sort_by,
        'sort_dir': sort_dir,
        'filters': filters,
    }


_PAYROLL_ROW_KEYS = ('payroll_id', 'total_students', 'present_count', 'payment', 'penalty')


def _row_without_payroll(row: dict) -> dict:
    return {k: v for k, v in row.items() if k not in _PAYROLL_ROW_KEYS}


def _strip_payroll_for_role(data: dict, role: str) -> dict:
    """Зарплата за урок (payroll) видна только superadmin — вырезаем для остальных."""
    if role == 'superadmin':
        return data
    if 'payroll' in data:
        data = {**data, 'payroll': None}
    if isinstance(data.get('rows'), list):
        data = {**data, 'rows': [_row_without_payroll(r) for r in data['rows']]}
    return data


class LessonListCreateView(APIView):
    """
    GET  /api/admin/lessons  — список уроков
    POST /api/admin/lessons  — создать урок (транзакция)
    """

    permission_classes = [ReadStaffWriteAdmin]

    def get(self, request: Request) -> Response:
        params = _parse_list_params(request)
        if request.query_params.get('include_missed') == '1':
            return Response(list_lesson_history(**params))
        data = services.list_lessons(**params)
        return Response(_strip_payroll_for_role(data, request.user.role))

    def post(self, request: Request) -> Response:
        serializer = LessonCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        denied = _reject_debt_override(request, serializer.validated_data)
        if denied is not None:
            return denied

        try:
            result = services.create_lesson_full(serializer.validated_data)
        except LessonWithoutPresentStudents as e:
            # Урок без присутствующих — перенос/отмена, а не занятие (спека
            # 2026-10-20-eduson-motivation-payroll-design §1.2): ошибка ввода.
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except UnpaidAttendanceBlocked as e:
            # code — чтобы суперадмин увидел модалку «записать в долг», а не
            # красную ошибку; остальным ролям фронт покажет обычный отказ.
            return Response({'error': str(e), 'code': UNPAID_ATTENDANCE_BLOCKED},
                            status=status.HTTP_400_BAD_REQUEST)
        except LessonAlreadyRecorded as e:
            # Тот же конфликт, что у преподавателя: занятие уже записано. Без этой
            # ветки исключение уходило наверх необработанным и админ видел голый
            # 500 вместо «урок уже записан». code — чтобы фронт мог показать это
            # спокойным сообщением, а не красной ошибкой (как в teacher SPA).
            return Response(
                {'error': str(e), 'code': LESSON_ALREADY_RECORDED},
                status=status.HTTP_409_CONFLICT,
            )
        except CoursePositionVanished as e:
            return Response({'error': str(e)}, status=status.HTTP_409_CONFLICT)

        full = services.get_lesson_full(result['lesson_id'])
        return Response(
            _strip_payroll_for_role(full, request.user.role),
            status=status.HTTP_201_CREATED,
        )


class LessonDetailView(APIView):
    """
    GET    /api/admin/lessons/:id  — полный урок
    PATCH  /api/admin/lessons/:id  — обновить meta
    DELETE /api/admin/lessons/:id  — удалить (CASCADE)
    """

    permission_classes = [ReadStaffWriteAdmin]

    def get(self, request: Request, pk: int) -> Response:
        lesson = services.get_lesson_full(pk)
        if lesson is None:
            raise NotFound({'error': 'Not found'})
        return Response(_journal_data(lesson, request.user.role))

    def patch(self, request: Request, pk: int) -> Response:
        serializer = LessonUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            updated = services.update_lesson(pk, serializer.validated_data)
        except SystemLessonProtected as e:
            return Response({'error': str(e)}, status=status.HTTP_409_CONFLICT)
        if updated is None:
            raise NotFound({'error': 'Not found'})
        return Response(updated)

    def delete(self, request: Request, pk: int) -> Response:
        try:
            ok = services.delete_lesson_full(pk)
        except (SystemLessonProtected, LessonHasMakeupResolutions) as e:
            return Response({'error': str(e)}, status=status.HTTP_409_CONFLICT)
        if not ok:
            raise NotFound({'error': 'Not found'})
        return Response(status=status.HTTP_204_NO_CONTENT)


def _journal_data(lesson, role):
    data = _strip_payroll_for_role(lesson, role)
    snapshot = json.dumps(data, default=str, sort_keys=True)
    return {**data, 'journal_version': hashlib.sha256(snapshot.encode()).hexdigest()}


class JournalConflict(Exception):
    """Карточка изменилась после загрузки."""


@transaction.atomic
def _save_journal(pk, changes, role):
    if not Lesson.objects.select_for_update().filter(pk=pk).exists():
        raise NotFound()
    payroll = Payroll.objects.select_for_update().filter(lesson_id=pk).first()
    current = _journal_data(services.get_lesson_full(pk), role)
    if current['journal_version'] != changes['version']:
        raise JournalConflict('Урок уже изменён. Обновите карточку и проверьте данные.')

    original = {a['student_id']: a['present'] for a in current['attendance']}
    # Сначала добавляем присутствующих, чтобы при замене единственного
    # пришедшего не получить промежуточный урок без учеников.
    for mark in sorted(changes['attendance'], key=lambda m: not m['present']):
        sid = mark['student_id']
        if sid not in original:
            raise ValidationError({'error': 'Ученика нет в ведомости.'})
        if original[sid] != mark['present']:
            if not services.update_attendance_cell(pk, sid, mark['present']):
                raise JournalConflict('Не удалось изменить посещаемость.')

    if changes['reset'] or changes.get('payroll'):
        if not payroll:
            raise JournalConflict('Начисление за урок отсутствует.')
        if changes['reset']:
            payroll_repository.reset_payroll(payroll.pk)
        if changes.get('payroll'):
            payroll_repository.update_payroll(payroll.pk, changes['payroll'])
    return _journal_data(services.get_lesson_full(pk), role)


class LessonJournalView(APIView):
    permission_classes = [ReadStaffWriteAdmin]
    parser_classes = [JSONParser]

    def get(self, request, pk):
        if request.user.role != 'superadmin':
            raise PermissionDenied()
        lesson = services.get_lesson_full(pk)
        if lesson is None:
            raise NotFound()
        try:
            count = int(request.query_params.get('present', ''))
        except ValueError:
            raise ValidationError({'error': 'Проверьте число присутствующих.'})
        if not 0 <= count <= len(lesson['attendance']):
            raise ValidationError({'error': 'Проверьте число присутствующих.'})
        result = preview_lesson(pk, count)
        return Response({'payment': result.payment, 'penalty': result.penalty,
                         'rule_note': result.rule_note})

    def patch(self, request, pk):
        if not isinstance(request.data, dict):
            raise ValidationError({'error': 'Ожидается объект изменений.'})
        serializer = JournalSaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            changes = serializer.validated_data
            if request.user.role != 'superadmin' and ('payroll' in changes or changes['reset']):
                raise PermissionDenied()
            return Response(_save_journal(pk, changes, request.user.role))
        except UnpaidAttendanceBlocked as e:
            return Response({'error': str(e), 'code': UNPAID_ATTENDANCE_BLOCKED}, status=400)
        except LessonWithoutPresentStudents as e:
            return Response({'error': str(e)}, status=400)
        except (SystemLessonProtected, AttendanceCompensatedElsewhere, JournalConflict,
                AttendanceHasScheduledMakeup, AttendanceLockedByTransfer) as e:
            return Response({'error': str(e)}, status=409)


class AttendanceCellView(APIView):
    """
    PATCH /api/admin/lessons/:lessonId/attendance/:studentId — toggle одной ячейки.
    """

    permission_classes = [ReadStaffWriteAdmin]

    def patch(self, request: Request, lesson_id: int, student_id: int) -> Response:
        serializer = AttendanceUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        denied = _reject_debt_override(request, serializer.validated_data)
        if denied is not None:
            return denied

        try:
            ok = services.update_attendance_cell(
                lesson_id, student_id, serializer.validated_data['present'],
                is_free=serializer.validated_data['is_free'],
                allow_debt=serializer.validated_data['allow_debt'],
            )
        except UnpaidAttendanceBlocked as e:
            return Response({'error': str(e), 'code': UNPAID_ATTENDANCE_BLOCKED},
                            status=status.HTTP_400_BAD_REQUEST)
        except LessonWithoutPresentStudents as e:
            # Снятие последнего пришедшего (§1.2 спеки 2026-10-20) — ошибка ввода.
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except (SystemLessonProtected, AttendanceCompensatedElsewhere,
                AttendanceHasScheduledMakeup, AttendanceLockedByTransfer) as e:
            return Response({'error': str(e)}, status=status.HTTP_409_CONFLICT)
        if not ok:
            raise NotFound({'error': 'Not found'})
        return Response({'ok': True})


class AttendanceUnpaidSkipView(APIView):
    """
    PATCH /api/admin/lessons/:lessonId/unpaid-skip/:studentId — ставит/снимает
    исход «неоплачиваемый пропуск» для ученика (в т.ч. на проведённом уроке и
    вновь добавленному ученику). Body: {value: bool}. 200 {ok:true} | 404 | 409.
    """

    permission_classes = [ReadStaffWriteAdmin]

    def patch(self, request: Request, lesson_id: int, student_id: int) -> Response:
        serializer = UnpaidSkipUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            ok = services.set_unpaid_skip(
                lesson_id, student_id, serializer.validated_data['value'])
        except LessonWithoutPresentStudents as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except SystemLessonProtected as e:
            return Response({'error': str(e)}, status=status.HTTP_409_CONFLICT)
        if not ok:
            raise NotFound({'error': 'Not found'})
        return Response({'ok': True})


class RecordUrlRuleView(APIView):
    """
    GET/PUT /api/admin/lessons/record-url-rule — правило «ссылка на запись урока
    обязательна» и исключения из него (спека 2026-11-16).

    GET → {required, teachers:[{id,name}], groups:[{id,name}], updated_at, updated_by}
    PUT {required, teacher_ids, group_ids} → то же; наборы заменяются целиком.

    Права (ReadStaffWriteSuperAdmin): читают manager/admin/superadmin, меняет только
    superadmin — страница «Настройки» доступна только ему. Аудит — журнал изменений
    (pghistory), не log_event: это настройка школы, а не событие безопасности.
    """

    permission_classes = [ReadStaffWriteSuperAdmin]

    def get(self, request: Request) -> Response:
        return Response(rule_payload())

    def put(self, request: Request) -> Response:
        serializer = RecordUrlRuleInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = request.user
        replace_rule(
            required=data['required'],
            teacher_ids=data['teacher_ids'],
            group_ids=data['group_ids'],
            updated_by=user.full_name or user.email,
        )
        return Response(rule_payload())
