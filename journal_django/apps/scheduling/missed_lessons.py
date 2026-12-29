from datetime import date, time

from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.cancellations.models import LessonCancellation
from apps.core.exceptions import Conflict
from apps.core.utils.dates import msk_now
from apps.groups.models import Group
from apps.memberships.models import GroupMembership
from apps.scheduling import repository
from apps.scheduling.models import MissedLessonReport, MissedLessonState, PlannedLesson
from apps.scheduling.occurrences import CANCELLED, DONE


class ReportConflict(Conflict):
    def __init__(self, message, *, code='lesson_plan_changed', **details):
        super().__init__(message, code=code, **details)


def lock_reporting_group(group_id):
    """Сериализует сдачу отчёта и решение. Порядок: группа → план → сигнал."""
    Group.objects.select_for_update(no_key=True).values_list('id', flat=True).get(pk=group_id)
    repository.lock_plan_rows(PlannedLesson.objects.filter(group_id=group_id, seq__isnull=False))


def open_reports(*, include_extra=False):
    reports = MissedLessonReport.objects.filter(state=MissedLessonState.OPEN)
    return reports if include_extra else reports.filter(assignment_id__isnull=True)


def effective_teacher(lesson):
    return lesson.substitute_teacher_id or lesson.teacher_id


def slot(lesson):
    return lesson.scheduled_date, lesson.scheduled_time


def _invalidate_registry():
    from apps.dashboard.registry_service import invalidate_registry_cache
    transaction.on_commit(invalidate_registry_cache)


def snapshot(lesson):
    return {
        'id': lesson.id, 'seq': lesson.seq, 'number': float(lesson.lesson_number),
        'date': lesson.scheduled_date.isoformat(),
        'time': lesson.scheduled_time.strftime('%H:%M'),
        'teacherId': effective_teacher(lesson),
    }


def blocker(group_id, day, at, *, include_unfilled=True):
    waiting = open_reports().filter(group_id=group_id).filter(
        Q(original_date__lt=day) | Q(original_date=day, original_time__lte=at),
    ).select_related('teacher').order_by('original_date', 'original_time').first()
    if waiting:
        return {
            'kind': 'waiting', 'id': waiting.planned_lesson_id, 'seq': waiting.seq,
            'date': waiting.original_date.isoformat(), 'time': waiting.original_time.strftime('%H:%M'),
            'teacherId': waiting.teacher_id,
            'teacherName': waiting.teacher.name,
        }
    if not include_unfilled:
        return None
    earlier = PlannedLesson.objects.filter(
        group_id=group_id, scheduled_date__lt=day, seq__isnull=False,
        fact_lesson__isnull=True, status='pending',
    ).select_related('teacher', 'substitute_teacher').order_by('scheduled_date', 'scheduled_time', 'id').first()
    if not earlier:
        return None
    teacher = earlier.substitute_teacher or earlier.teacher
    return {'kind': 'unfilled', **snapshot(earlier), 'teacherName': teacher.name if teacher else None}


def require_clear(group_id, day, at, *, include_unfilled=True):
    blocked = blocker(group_id, day, at, include_unfilled=include_unfilled)
    if blocked:
        message = f"Сначала должен быть закрыт урок №{blocked['seq']} от {blocked['date']}."
        if blocked['kind'] == 'waiting':
            message = f"Менеджер ещё не обработал сигнал по уроку №{blocked['seq']} от {blocked['date']}."
        raise ReportConflict(message, code='lesson_report_blocked', blocker=blocked)


def waiting_for(lesson):
    # Id сохраняется при переносе времени, исходный слот — при пересборке плана.
    return open_reports().filter(group_id=lesson.group_id).filter(
        Q(planned_lesson_id=lesson.pk) |
        Q(original_date=lesson.scheduled_date, original_time=lesson.scheduled_time),
    )


def guard_fact_match(group_id, day, number):
    # link_facts может привязать свободный факт по номеру или по дате.
    lock_reporting_group(group_id)
    if open_reports().filter(group_id=group_id).filter(
        Q(original_date=day) | Q(lesson_number=number),
    ).exists():
        raise ReportConflict('По этому номеру или дате есть открытый сигнал. Сверьте расписание.',
                             code='lesson_report_blocked')


def require_queue_if_reported(group_id, lesson_id):
    lesson = PlannedLesson.objects.filter(pk=lesson_id, group_id=group_id).first()
    if lesson and waiting_for(lesson).exists():
        raise ReportConflict('По занятию есть открытый сигнал. Обработайте его в Дашборде.',
                             code='lesson_report_blocked')


def check_snapshot(lesson, expected):
    if lesson is None:
        raise ReportConflict('Занятие изменилось. Обновите расписание и откройте нужный урок.')
    actual = snapshot(lesson)
    if all(actual[key] == value for key, value in expected.items()):
        return
    message = 'План изменился. Проверьте данные урока и подтвердите отчёт ещё раз.'
    if actual['teacherId'] != expected['teacherId']:
        message = 'Назначение изменилось. Занятие передано другому преподавателю.'
    elif actual['date'] != expected['date'] or actual['time'] != expected['time']:
        message = f"Новое время урока — {actual['date']}, {actual['time']} МСК. Проверьте отчёт."
    elif actual['seq'] != expected['seq']:
        message = f"Номер урока изменился с №{expected['seq']} на №{actual['seq']}. Проверьте отчёт."
    raise ReportConflict(message, lesson=actual)


def lesson_for_report(lesson_id):
    lesson = PlannedLesson.objects.filter(pk=lesson_id, seq__isnull=False,
                                          group__active=True).exclude(status=CANCELLED).first()
    if lesson is None:
        raise NotFound('Занятие не найдено.')
    return lesson


def teacher_report_status(lesson_id, teacher_id):
    lesson = lesson_for_report(lesson_id)
    if teacher_id is None or effective_teacher(lesson) != teacher_id:
        raise PermissionDenied()
    day, at = slot(lesson)
    waiting = waiting_for(lesson).exists()
    now = msk_now()
    return {'lesson': snapshot(lesson), 'waiting': waiting,
            'available': (day, at) <= (now.date(), now.time()),
            'done': lesson.fact_lesson_id is not None or lesson.status == DONE,
            'blocker': None if waiting else blocker(lesson.group_id, day, at)}


@transaction.atomic
def submit_missed(lesson_id, account, data):
    original = lesson_for_report(lesson_id)
    if account.teacher_id is None or effective_teacher(original) != account.teacher_id:
        raise PermissionDenied()
    lock_reporting_group(original.group_id)
    lesson = lesson_for_report(lesson_id)
    if effective_teacher(lesson) != account.teacher_id:
        raise PermissionDenied()
    check_snapshot(lesson, data['expected'])
    day, at = slot(lesson)
    if lesson.fact_lesson_id is not None or lesson.status == DONE:
        raise ReportConflict('По этому занятию уже сохранён отчёт.')
    now = msk_now()
    if (day, at) > (now.date(), now.time()):
        raise ValidationError('Отметить занятие можно после его начала.')
    fields = {key: data.get(key) for key in
              ('side', 'agreement', 'comment', 'proposed_date', 'proposed_time')}
    existing = open_reports().filter(group_id=lesson.group_id, original_date=day,
                                     original_time=at).first()
    if existing and existing.submitted_by_id == account.id and all(
        getattr(existing, key) == value for key, value in fields.items()
    ):
        return existing
    if waiting_for(lesson).exclude(original_date=day, original_time=at).exists():
        raise ReportConflict('По занятию есть сигнал. Менеджеру нужно сверить расписание.',
                             code='missed_report_needs_review')
    require_clear(lesson.group_id, day, at)
    _invalidate_registry()
    from apps.payroll.missed import late_penalty
    return MissedLessonReport.objects.create(
        late_penalty=late_penalty(day, now.date()),
        group_id=lesson.group_id, planned_lesson=lesson, teacher_id=account.teacher_id,
        expected_count=GroupMembership.objects.filter(
            group_id=lesson.group_id, active=True,
        ).values("student_id").distinct().count(),
        submitted_by=account, original_date=day, original_time=at, seq=lesson.seq,
        lesson_number=lesson.lesson_number, **fields,
    )


def matching_slots(report):
    matches = PlannedLesson.objects.filter(
        group_id=report.group_id, seq__isnull=False, scheduled_date=report.original_date,
        scheduled_time=report.original_time, fact_lesson__isnull=True,
    ).exclude(status__in=[CANCELLED, DONE]).filter(
        Q(substitute_teacher_id=report.teacher_id) |
        Q(substitute_teacher_id__isnull=True, teacher_id=report.teacher_id),
    )
    if report.planned_lesson_id is not None:
        return matches.filter(pk=report.planned_lesson_id)
    return matches.filter(seq=report.seq, lesson_number=report.lesson_number)


@transaction.atomic
def resolve(report_id, data, request):
    from apps.scheduling import services
    from apps.scheduling.serializers import PlanCancelSerializer

    report = MissedLessonReport.objects.filter(pk=report_id).first()
    if report is None:
        raise NotFound('Сигнал не найден.')
    if report.assignment_id is not None:
        from apps.scheduling.extra_reports import resolve_extra
        result = resolve_extra(report, data, request)
        _invalidate_registry()
        return result
    if data['action'] == 'burn':
        raise ValidationError('Сжечь можно только пропущенную отработку.')
    lock_reporting_group(report.group_id)
    report = MissedLessonReport.objects.select_for_update().get(pk=report_id)
    if report.state != MissedLessonState.OPEN:
        raise ReportConflict('Сигнал уже обработан.', code='missed_report_resolved')
    matches = list(matching_slots(report)[:2])
    if len(matches) != 1 and data['action'] != 'withdraw':
        raise ReportConflict('Исходная встреча изменилась. Сверьте расписание группы.',
                             code='missed_report_needs_review')
    lesson = matches[0] if len(matches) == 1 else None
    if data['action'] == 'withdraw':
        report.state = MissedLessonState.WITHDRAWN
        report.resolution_note = data['note']
    else:
        if PlannedLesson.objects.filter(group_id=report.group_id, seq__gt=lesson.seq,
                                        fact_lesson__isnull=False).exists():
            raise ReportConflict('В плане уже есть проведённые занятия после исходного. Требуется сверка.',
                                 code='missed_report_needs_review')
        moving = data['action'] == 'move'
        payload = {
            'lesson_date': report.original_date.isoformat(), 'side': report.side,
            'reason_id': data['reason_id'], 'notified_on': data.get('notified_on'),
        }
        if moving:
            target = date.fromisoformat(data['new_date']), time.fromisoformat(data['new_time'])
            now = msk_now()
            if target <= (now.date(), now.time()):
                raise ValidationError({'new_date': 'Укажите будущие дату и время занятия.'})
            payload.update(new_date=data['new_date'], new_time=data['new_time'])
        serializer = PlanCancelSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        services.cancel(report.group_id, lesson.id, serializer.validated_data, request,
                        resolving_missed=True)
        lesson.refresh_from_db()
        if slot(lesson) == (report.original_date, report.original_time):
            raise ValidationError('В конце курса нет свободного слота. Укажите дату переноса.')
        report.state = MissedLessonState.MOVED if moving else MissedLessonState.CANCELLED
        report.target_date, report.target_time = slot(lesson)
        report.cancellation = LessonCancellation.objects.get(
            group_id=report.group_id, lesson_date=report.original_date,
            scheduled_time=report.original_time,
        )
    if lesson is not None:
        report.planned_lesson = lesson
    report.resolved_by = request.user
    report.resolved_at = msk_now()
    report.save()
    _invalidate_registry()
    return report
