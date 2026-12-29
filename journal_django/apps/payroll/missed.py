from decimal import Decimal

from apps.payroll.models import PayRateVersion


def late_penalty(lesson_day, submission_day):
    if submission_day <= lesson_day:
        return Decimal('0')
    rate = PayRateVersion.objects.filter(effective_from__lte=lesson_day).order_by('-effective_from').first()
    if rate is None:
        return Decimal('40')
    return rate.missed_penalty_amount if rate.penalty_enabled else Decimal('0')


def charges():
    from apps.scheduling.models import MissedLessonReport, MissedLessonState

    return MissedLessonReport.objects.filter(late_penalty__gt=0).exclude(
        state=MissedLessonState.WITHDRAWN,
    ).order_by()
