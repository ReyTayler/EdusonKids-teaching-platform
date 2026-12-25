"""Пагинированная история фактов и исходных встреч, отмеченных «Не был»."""
from django.db.models import Case, CharField, Count, F, Q, TimeField, Value, When

from apps.lessons.models import Lesson
from apps.lessons.repository import _apply_filters
from apps.scheduling.models import MissedLessonReport, MissedLessonState


_SORT_FIELDS = {
    'lesson_date': 'entry_date',
    'lesson_number': 'entry_number',
    'group_name': 'entry_group_name',
    'teacher_name': 'entry_teacher_name',
    'lesson_type': 'entry_type',
    'outcome': 'entry_outcome',
}
_MISSED_FILTERS = {
    'group_id': 'group_id',
    'teacher_id': 'teacher_id',
    'lesson_date_from': 'original_date__gte',
    'lesson_date_to': 'original_date__lte',
    'group_name': 'group__name__icontains',
    'teacher_name': 'teacher__name__icontains',
}


def _project(query, *, identifier, date, time, lesson_type, outcome, state):
    return query.order_by().values(
        entry_id=identifier,
        entry_group_id=F('group_id'),
        entry_teacher_id=F('teacher_id'),
        entry_group_name=F('group__name'),
        entry_teacher_name=F('teacher__name'),
        entry_date=date,
        entry_time=time,
        entry_number=F('lesson_number'),
        entry_type=lesson_type,
        entry_outcome=outcome,
        entry_state=state,
        entry_expected=F("expected_count"),
        entry_present=F("present_count"),
    )


def list_lesson_history(*, page, page_size, sort_by, sort_dir, filters):
    facts = _apply_filters(Lesson.objects.all(), filters)
    missed = MissedLessonReport.objects.exclude(state=MissedLessonState.WITHDRAWN)
    missed = missed.filter(**{
        lookup: filters[key] for key, lookup in _MISSED_FILTERS.items() if filters.get(key)
    })

    outcome = filters.get('outcome')
    if outcome == 'missed':
        facts = facts.none()
    elif outcome == 'held':
        facts = facts.exclude(lesson_type='burned')
    elif outcome == 'burned':
        facts = facts.filter(lesson_type='burned')
    if filters.get('lesson_type') == 'extra':
        missed = missed.filter(assignment_id__isnull=False)
    elif filters.get('lesson_type'):
        missed = missed.none()
    if outcome in ('held', 'burned'):
        missed = missed.none()

    recorded = _project(
        facts.annotate(
            expected_count=Count("attendance"),
            present_count=Count("attendance", filter=Q(attendance__present=True)),
        ), identifier=F('pk'), date=F('lesson_date'), time=Value(None, output_field=TimeField()),
        lesson_type=F('lesson_type'),
        outcome=Case(When(lesson_type='burned', then=Value('burned')), default=Value('held')),
        state=Value(None, output_field=CharField()),
    )
    reported_missed = _project(
        missed.annotate(present_count=Value(0)), identifier=F('meeting_id'), date=F('original_date'), time=F('original_time'),
        lesson_type=Case(When(assignment_id__isnull=False, then=Value('extra')),
                         default=Value(None, output_field=CharField())),
        outcome=Value('missed'), state=F('state'),
    )
    ordering = _SORT_FIELDS.get(sort_by, 'entry_date')
    prefix = '' if sort_dir == 'asc' else '-'
    results = recorded.union(reported_missed, all=True).order_by(
        prefix + ordering, '-entry_date', '-entry_time', 'entry_outcome', '-entry_id',
    )
    offset = (page - 1) * page_size
    rows = [{
        'id': row['entry_id'], 'group_id': row['entry_group_id'],
        'teacher_id': row['entry_teacher_id'], 'group_name': row['entry_group_name'],
        'teacher_name': row['entry_teacher_name'], 'lesson_date': row['entry_date'],
        'lesson_time': row['entry_time'].strftime('%H:%M') if row['entry_time'] else None,
        'lesson_number': row['entry_number'], 'lesson_type': row['entry_type'],
        'expected_count': row['entry_expected'], 'present_count': row['entry_present'],
        'outcome': row['entry_outcome'], 'report_state': row['entry_state'],
    } for row in results[offset:offset + page_size]]
    return {'rows': rows, 'total': results.count(), 'page': page, 'page_size': page_size}
