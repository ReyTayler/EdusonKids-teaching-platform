from django.db.models import Case, Exists, OuterRef, Q, When
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.pagination import StandardPagination
from apps.core.permissions import IsManagerOrAdmin
from apps.scheduling import missed_lessons
from apps.scheduling.exceptions import PlanLessonChanged
from apps.scheduling.missed_serializers import ExtraDecisionSerializer, MissedLessonDecisionSerializer
from apps.scheduling.models import MissedLessonReport, MissedLessonState, PlannedLesson
from apps.scheduling.occurrences import CANCELLED, DONE


def _resolver_name(report):
    if not report.resolved_by_id:
        return None
    return (report.resolved_by.full_name or '').strip() or f'Сотрудник №{report.resolved_by_id}'


def _report_data(report):
    return {
        'kind': report.kind, 'student_name': report.student.full_name if report.student_id else None,
        'source_lesson_id': report.source_lesson_id,
        'meeting_id': report.meeting_id, 'expected_count': report.expected_count,
        'id': report.pk, 'group_id': report.group_id, 'group_name': report.group.name,
        'teacher_name': report.teacher.name, 'seq': report.seq, 'date': report.original_date,
        'time': report.original_time.strftime('%H:%M'), 'side': report.side,
        'comment': report.comment, 'agreement': report.agreement,
        'proposed_date': report.proposed_date, 'proposed_time': report.proposed_time,
        'state': report.state, 'created_at': report.created_at,
        'resolved_at': report.resolved_at, 'resolved_by': _resolver_name(report),
        'target_date': report.target_date, 'target_time': report.target_time,
        'resolution_note': report.resolution_note,
        'needs_review': report.state == MissedLessonState.OPEN and report.assignment_id is None and not report.slot_matches,
    }


def _reports():
    matches = PlannedLesson.objects.filter(
        group_id=OuterRef('group_id'), scheduled_date=OuterRef('original_date'),
        scheduled_time=OuterRef('original_time'), seq__isnull=False, fact_lesson__isnull=True,
    ).exclude(status__in=[CANCELLED, DONE]).filter(
        Q(substitute_teacher_id=OuterRef('teacher_id')) |
        Q(substitute_teacher_id__isnull=True, teacher_id=OuterRef('teacher_id')),
    )
    return MissedLessonReport.objects.select_related('group', 'teacher', 'resolved_by', 'student').annotate(
        slot_matches=Case(
            When(planned_lesson__isnull=True, then=Exists(matches.filter(
                seq=OuterRef('seq'), lesson_number=OuterRef('lesson_number'),
            ))),
            default=Exists(matches.filter(pk=OuterRef('planned_lesson_id'))),
        ),
    )


class MissedLessonQueueView(APIView):
    permission_classes = [IsManagerOrAdmin]

    def get(self, request):
        state = request.query_params.get('state', 'open')
        if state not in ('open', 'processed'):
            raise ValidationError({'state': 'Выберите открытые либо обработанные сигналы.'})
        reports = _reports()
        if request.query_params.get('options') == '1':
            return Response({
                'teachers': reports.order_by('teacher__name', 'teacher_id')
                    .values_list('teacher_id', 'teacher__name').distinct(),
                'groups': reports.order_by('group__name', 'group_id')
                    .values_list('group_id', 'group__name').distinct(),
            })
        for key in ('group_id', 'teacher_id'):
            value = request.query_params.get(key)
            if value:
                if not value.isdecimal() or len(value) > 18:
                    raise ValidationError({key: 'Проверьте идентификатор.'})
                reports = reports.filter(**{key: int(value)})
        side = request.query_params.get('side')
        if side:
            if side not in ('teacher', 'client'):
                raise ValidationError({'side': 'Выберите преподавателя или клиента.'})
            reports = reports.filter(side=side)
        decision = request.query_params.get('decision')
        if state == 'open':
            if decision:
                raise ValidationError({'decision': 'Решение есть только у обработанных сигналов.'})
            reports = reports.filter(state=MissedLessonState.OPEN).order_by('created_at', 'pk')
        else:
            reports = reports.exclude(state=MissedLessonState.OPEN).order_by('-resolved_at', '-pk')
            if decision:
                if decision not in (MissedLessonState.CANCELLED, MissedLessonState.MOVED,
                                    MissedLessonState.WITHDRAWN, MissedLessonState.BURNED):
                    raise ValidationError({'decision': 'Неизвестное решение.'})
                reports = reports.filter(state=decision)
        paginator = StandardPagination()
        page = paginator.paginate_queryset(reports, request, view=self)
        response = paginator.get_paginated_response([_report_data(report) for report in page])
        response.data['open_total'] = (response.data['total'] if state == 'open'
                                       else missed_lessons.open_reports(include_extra=True).count())
        return response


class MissedLessonDetailView(APIView):
    permission_classes = [IsManagerOrAdmin]

    def get(self, request, pk):
        return Response(_report_data(get_object_or_404(_reports(), pk=pk)))


class MissedMeetingDetailView(APIView):
    permission_classes = [IsManagerOrAdmin]

    def get(self, request, meeting_id):
        report = get_object_or_404(_reports(), meeting_id=meeting_id)
        return Response(_report_data(report))


class MissedLessonDecisionView(APIView):
    permission_classes = [IsManagerOrAdmin]

    def post(self, request, pk: int):
        report = get_object_or_404(MissedLessonReport, pk=pk)
        decision = ExtraDecisionSerializer if report.assignment_id is not None else MissedLessonDecisionSerializer
        serializer = decision(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            report = missed_lessons.resolve(pk, serializer.validated_data, request)
        except PlanLessonChanged as exc:
            raise missed_lessons.ReportConflict(str(exc)) from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return Response({'id': report.id, 'state': report.state})
