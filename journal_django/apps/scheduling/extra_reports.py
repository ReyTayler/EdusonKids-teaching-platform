"""Отчёты по индивидуальным назначениям. Блокируется только одна резолюция."""
from datetime import date, time

from django.db import transaction
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from apps.core.utils.dates import msk_now
from apps.extra_lessons import services
from apps.extra_lessons.exceptions import StudentNotAbsent
from apps.extra_lessons.models import AbsenceResolution, EXTRA, MAKEUP, MAKEUP_SCHEDULED
from apps.lessons.exceptions import UnpaidAttendanceBlocked
from apps.scheduling.missed_lessons import ReportConflict, _invalidate_registry, open_reports
from apps.scheduling.models import MissedLessonReport, MissedLessonState


def _assignment(pk, teacher_id, *, lock=False):
    qs = AbsenceResolution.objects.select_related('missed_lesson__group', 'group', 'student')
    if lock:
        qs = qs.select_for_update(of=('self',))
    row = qs.filter(pk=pk, status=MAKEUP_SCHEDULED, fact_lesson__isnull=True).first()
    if row is None or not row.scheduled_date or not row.scheduled_time:
        raise NotFound('Назначение уже изменено. Обновите календарь.')
    if not teacher_id or row.assigned_teacher_id != teacher_id:
        raise PermissionDenied()
    return row


def _snapshot(row):
    group = row.missed_lesson.group if row.missed_lesson_id else row.group
    return {
        'id': row.pk, 'teacherId': row.assigned_teacher_id, 'studentId': row.student_id,
        'date': row.scheduled_date.isoformat(), 'time': row.scheduled_time.strftime('%H:%M'),
        'kind': row.kind, 'studentName': row.student.full_name,
        'sourceLessonId': row.missed_lesson_id, 'groupId': group.pk,
        'groupName': group.name,
    }


def _started(row):
    now = msk_now()
    return (row.scheduled_date, row.scheduled_time) <= (now.date(), now.time())


def extra_status(pk, teacher_id):
    row = _assignment(pk, teacher_id)
    return {'lesson': _snapshot(row), 'waiting': open_reports(include_extra=True).filter(
        assignment_id=pk).exists(), 'available': _started(row), 'done': False, 'blocker': None}


@transaction.atomic
def submit_extra(pk, account, data):
    row = _assignment(pk, account.teacher_id, lock=True)
    expected = data['expected']
    actual = _snapshot(row)
    if any(actual.get(k) != v for k, v in expected.items()):
        raise ReportConflict('Назначение изменилось. Обновите календарь.')
    if not _started(row):
        raise ValidationError('Отметить занятие можно после его начала.')
    fields = {key: data.get(key) for key in
              ('side', 'agreement', 'comment', 'proposed_date', 'proposed_time')}
    existing = open_reports(include_extra=True).filter(assignment_id=pk).first()
    if existing:
        if existing.submitted_by_id == account.pk and all(
                getattr(existing, key) == value for key, value in fields.items()):
            return existing
        raise ReportConflict('Сигнал уже ждёт решения менеджера.')
    source = row.missed_lesson
    _invalidate_registry()
    from apps.payroll.missed import late_penalty
    return MissedLessonReport.objects.create(
        late_penalty=late_penalty(row.scheduled_date, msk_now().date()),
        group_id=source.group_id if source else row.group_id, assignment_id=pk, kind=row.kind,
        student_id=row.student_id, source_lesson_id=row.missed_lesson_id, expected_count=1,
        submitted_by=account, teacher_id=account.teacher_id, original_date=row.scheduled_date,
        original_time=row.scheduled_time, seq=None,
        lesson_number=source.lesson_number if source else row.target_lesson_number, **fields,
    )


def resolve_extra(report, data, request):
    # Сначала назначение, затем сигнал. Транзакция открыта в resolve().
    row = (AbsenceResolution.objects.select_for_update(of=('self',))
           .select_related('missed_lesson').filter(pk=report.assignment_id).first())
    report = MissedLessonReport.objects.select_for_update().get(pk=report.pk)
    if report.state != MissedLessonState.OPEN:
        raise ReportConflict('Сигнал уже обработан.', code='missed_report_resolved')
    action = data['action']
    if action == 'withdraw':
        report.state = MissedLessonState.WITHDRAWN
    elif (not row or row.status != MAKEUP_SCHEDULED or row.fact_lesson_id or
          (row.missed_lesson.group_id if row.missed_lesson_id else row.group_id) != report.group_id or
          row.assigned_teacher_id != report.teacher_id or row.student_id != report.student_id or
          row.kind != report.kind or row.missed_lesson_id != report.source_lesson_id or
          (row.scheduled_date, row.scheduled_time) != (report.original_date, report.original_time)):
        raise ReportConflict('Назначение изменилось. Сверьте расписание и отзовите сигнал.')
    elif action == 'move':
        day, at = date.fromisoformat(data['new_date']), time.fromisoformat(data['new_time'])
        now = msk_now()
        if (day, at) <= (now.date(), now.time()):
            raise ValidationError({'new_date': 'Укажите будущие дату и время занятия.'})
        services.move_assignment(row, day, at)
        report.target_date, report.target_time = day, at
        report.state = MissedLessonState.MOVED
    elif action == 'burn' and row.kind == MAKEUP:
        # Штатное сгорание работает только с pending. При отказе откатываем
        # и снятие назначения, и уведомление, и решение по сигналу.
        services.cancel_assignment(row.pk, request, resolving_report=True)
        try:
            burned = services.burn(row.pk, request=request, burn_date=msk_now().date().isoformat())
        except (UnpaidAttendanceBlocked, StudentNotAbsent) as exc:
            raise ReportConflict(str(exc)) from exc
        if not burned:
            raise ReportConflict('Не удалось списать занятие. Проверьте пропуск.')
        report.state = MissedLessonState.BURNED
    elif action == 'cancel' and row.kind == EXTRA:
        services.cancel_assignment(row.pk, request, resolving_report=True)
        report.state = MissedLessonState.CANCELLED
    else:
        raise ValidationError('Это решение недоступно для данного вида урока.')
    report.resolution_note = data['note']
    report.resolved_by = request.user
    report.resolved_at = msk_now()
    report.save()
    return report
