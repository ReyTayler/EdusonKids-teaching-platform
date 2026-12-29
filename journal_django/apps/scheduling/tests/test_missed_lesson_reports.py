from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from queue import Queue
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
from django.db import connection, connections, transaction
from rest_framework.test import APIClient

from apps.accounts.models import Account
from apps.cancellations.models import CancellationReason, LessonCancellation
from apps.core.utils.dates import msk_now
from apps.dashboard.fill_service import unfilled_lessons
from apps.dashboard.registry_service import _build_today_stream
from apps.directions.models import Direction
from apps.groups.models import Group, GroupScheduleSlot
from apps.lessons.models import Lesson
from apps.memberships.models import GroupMembership
from apps.scheduling import missed_lessons
from apps.scheduling.models import MissedLessonReport, PlannedLesson
from apps.students.models import Student
from apps.teacher_spa.tests.payloads import with_feedback
from apps.teachers.models import Teacher

pytestmark = pytest.mark.django_db(transaction=True)


def api(account):
    client = APIClient()
    client.force_authenticate(account)
    return client


@pytest.fixture
def school(settings):
    settings.PAYMENT_BALANCE_GUARD = False
    now = msk_now()
    teacher = Teacher.objects.create(name='Тест преподавателя отчётов', created_at=now)
    teacher_account = Account.objects.create(email='outcomes-teacher@example.test', role='teacher', teacher=teacher)
    manager = Account.objects.create(email='outcomes-manager@example.test', role='manager')
    direction = Direction.objects.create(name='Курс для проверки отчётов', total_lessons=4)
    group = Group.objects.create(name='Индив отчётности', teacher=teacher, direction=direction,
                                 is_individual=True, lesson_duration_minutes=60, created_at=now)
    student = Student.objects.create(full_name='Учебный ученик', created_at=now)
    GroupMembership.objects.create(group=group, student=student)
    earlier, later = [
        PlannedLesson.objects.create(group=group, teacher=teacher, seq=index, lesson_number=index,
                                     scheduled_date=now.date() - timedelta(days=4-index),
                                     scheduled_time=time(10), created_at=now, updated_at=now)
        for index in (1, 2)
    ]
    reason = CancellationReason.objects.create(
        side='teacher', name='Тест причины', position=100, compensation=False,
    )
    missed = missed_lessons.snapshot(earlier)
    missed_data = {'expected': missed, 'side': 'teacher', 'comment': 'Преподаватель заболел',
                   'agreement': 'discussing'}
    decision = {'action': 'move', 'reason_id': reason.id, 'new_time': '14:00',
                'new_date': (now.date() + timedelta(days=2)).isoformat()}

    def held_data(position):
        return with_feedback({
            'group': group.name, 'date': position.scheduled_date.isoformat(), 'plannedLessonId': position.id,
            'expected': missed_lessons.snapshot(position),
            'students': [{'id': student.pk, 'name': student.full_name, 'present': True}],
        })

    return SimpleNamespace(group=group, teacher=teacher_account, manager=manager, earlier=earlier,
                           later=later, missed_data=missed_data, held_data=held_data, decision=decision,
                           missed_url=f'/api/lesson-reports/{earlier.id}/missed')


def submit_signal(school):
    response = api(school.teacher).post(school.missed_url, school.missed_data, format='json')
    assert response.status_code == 200, response.json()
    report_id = response.json()['id']
    return report_id, f'/api/admin/dashboard/missed-lessons/{report_id}/resolve'


def concurrent_request(pool, account, url, payload):
    pid = Queue()

    def post():
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_backend_pid()')
                pid.put(cursor.fetchone()[0])
            response = api(account).post(url, payload, format='json')
            return response.status_code, response.json()
        finally:
            connections.close_all()

    future = pool.submit(post)
    participant = pid.get(timeout=10)
    deadline = monotonic() + 10
    while monotonic() < deadline:
        with connection.cursor() as cursor:
            cursor.execute('SELECT pg_backend_pid() = ANY(pg_blocking_pids(%s))', [participant])
            if cursor.fetchone()[0]:
                return future
        if future.done():
            pytest.fail(f'Запрос завершился без ожидания блокировки: {future.result()}')
        sleep(0.01)
    pytest.fail('Второй запрос не дождался блокировки PostgreSQL')


def test_teacher_first_cannot_save_until_manager_commits(school, monkeypatch):
    report_id, decision_url = submit_signal(school)
    original_check = missed_lessons.require_clear
    competing = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        def check_while_manager_waits(*args, **kwargs):
            competing.append(concurrent_request(pool, school.manager, decision_url, school.decision))
            assert not Lesson.objects.filter(group=school.group).exists()
            return original_check(*args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(missed_lessons, 'require_clear', check_while_manager_waits)
            blocked = api(school.teacher).post('/api/submitLesson', school.held_data(school.later), format='json')
        assert blocked.status_code == 409, blocked.json()
        assert blocked.json()['code'] == 'lesson_report_blocked'
        assert blocked.json()['blocker']['seq'] == 1
        status, body = competing[0].result(timeout=10)
    assert status == 200, body
    assert MissedLessonReport.objects.get(pk=report_id).state == 'moved'
    school.later.refresh_from_db()
    recorded = api(school.teacher).post('/api/submitLesson', school.held_data(school.later), format='json')
    assert recorded.status_code == 200 and recorded.json()['success'], recorded.json()
    assert Lesson.objects.filter(group=school.group, lesson_number=1).count() == 1


@pytest.mark.parametrize('manager_rolls_back', [False, True])
def test_manager_first_protects_stale_form_or_preserves_blocker(school, manager_rolls_back):
    report_id, decision_url = submit_signal(school)
    stale_payload = school.held_data(school.later)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            resolved = api(school.manager).post(decision_url, school.decision, format='json')
            assert resolved.status_code == 200, resolved.json()
            future = concurrent_request(pool, school.teacher, '/api/submitLesson', stale_payload)
            if manager_rolls_back:
                transaction.set_rollback(True)
        status, body = future.result(timeout=10)
    assert status == 409, body
    assert not Lesson.objects.filter(group=school.group).exists()
    if manager_rolls_back:
        assert body['code'] == 'lesson_report_blocked'
        assert MissedLessonReport.objects.get(pk=report_id).state == 'open'
        assert not LessonCancellation.objects.filter(group=school.group).exists()
    else:
        assert body['code'] == 'lesson_plan_changed'
        assert body['lesson']['id'] == school.later.id
        assert body['lesson']['seq'] == 1
        assert LessonCancellation.objects.filter(group=school.group).count() == 1


def test_manager_first_allows_current_number(school):
    # Разовый перенос может сохранить номер, хотя соседние встречи поменяли порядок.
    PlannedLesson.objects.filter(pk=school.earlier.id).update(seq=3, lesson_number=3)
    PlannedLesson.objects.filter(pk=school.later.id).update(seq=1, lesson_number=1)
    PlannedLesson.objects.filter(pk=school.earlier.id).update(seq=2, lesson_number=2)
    school.earlier.refresh_from_db()
    school.later.refresh_from_db()
    school.missed_data['expected'] = missed_lessons.snapshot(school.earlier)
    _, decision_url = submit_signal(school)
    payload = school.held_data(school.later)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            resolved = api(school.manager).post(decision_url, school.decision, format='json')
            assert resolved.status_code == 200, resolved.json()
            future = concurrent_request(pool, school.teacher, '/api/submitLesson', payload)
        status, body = future.result(timeout=10)
    assert status == 200 and body['success'], body
    assert Lesson.objects.filter(group=school.group, lesson_number=1).count() == 1


def test_same_day_blocks_both_outcomes_and_legacy_path(school):
    PlannedLesson.objects.filter(pk=school.later.id).update(
        scheduled_date=school.earlier.scheduled_date, scheduled_time=time(12),
    )
    school.later.refresh_from_db()
    report_id, _ = submit_signal(school)
    assert submit_signal(school)[0] == report_id
    assert MissedLessonReport.objects.count() == 1
    payload = school.held_data(school.later)
    del payload['expected']
    del payload['plannedLessonId']
    result = api(school.teacher).post('/api/submitLesson', payload, format='json')
    assert result.status_code == 409 and result.json()['code'] == 'lesson_report_blocked'
    result = api(school.teacher).post(f'/api/lesson-reports/{school.later.id}/missed', {
        **school.missed_data, 'expected': missed_lessons.snapshot(school.later),
    }, format='json')
    assert result.status_code == 409
    assert not [row for row in unfilled_lessons() if row['group_id'] == school.group.id]


def test_rebuilt_position_recovers_signal_and_decisions_are_single_use(school):
    report_id, decision_url = submit_signal(school)
    school.earlier.delete()
    assert MissedLessonReport.objects.get(pk=report_id).planned_lesson_id is None
    queue = api(school.manager).get('/api/admin/dashboard/missed-lessons')
    assert queue.json()['rows'][0]['needs_review']
    teacher = school.teacher.teacher
    original = school.missed_data['expected']
    PlannedLesson.objects.create(
        group=school.group, teacher=teacher, seq=1, lesson_number=1, scheduled_date=original['date'],
        scheduled_time=original['time'], created_at=msk_now(), updated_at=msk_now(),
    )
    manager = api(school.manager)
    first = manager.post(decision_url, school.decision, format='json')
    assert first.status_code == 200, first.json()
    second = manager.post(decision_url, school.decision, format='json')
    assert second.status_code == 409
    assert LessonCancellation.objects.filter(group=school.group).count() == 1


def test_teacher_cannot_report_for_slot_assigned_to_another_teacher(school):
    substitute = Teacher.objects.create(name='Замена', created_at=msk_now())
    PlannedLesson.objects.filter(pk=school.earlier.id).update(substitute_teacher=substitute)
    response = api(school.teacher).post(school.missed_url, school.missed_data, format='json')
    assert response.status_code == 403
    assert not MissedLessonReport.objects.exists()


def test_cancellation_requires_a_future_course_slot(school):
    report_id, decision_url = submit_signal(school)
    manager = api(school.manager)
    cancel = {'action': 'cancel', 'reason_id': school.decision['reason_id']}
    unavailable = manager.post(decision_url, cancel, format='json')
    assert unavailable.status_code == 400, unavailable.json()
    assert MissedLessonReport.objects.get(pk=report_id).state == 'open'
    assert not LessonCancellation.objects.filter(group=school.group).exists()
    today = msk_now().date()
    tomorrow = today + timedelta(days=1)
    GroupScheduleSlot.objects.create(
        group=school.group, day_of_week=(tomorrow.weekday() + 1) % 7,
        start_time=time(10), effective_from=today,
    )
    resolved = manager.post(decision_url, cancel, format='json')
    assert resolved.status_code == 200, resolved.json()
    report = MissedLessonReport.objects.get(pk=report_id)
    assert report.state == 'cancelled'
    assert report.target_date == tomorrow


def test_admin_sees_reported_and_unreported_lessons_in_their_own_places(school):
    report_id, decision_url = submit_signal(school)
    manager = api(school.manager)
    stream = _build_today_stream(school.earlier.scheduled_date)
    assert next(row for row in stream if row['group_id'] == school.group.id)['status'] == 'missed'
    plan = manager.get(f'/api/admin/groups/{school.group.pk}/plan').json()
    assert next(row for row in plan if row['id'] == school.earlier.pk)['report_waiting']
    fill = manager.get('/api/admin/dashboard/unfilled-lessons').json()
    assert [row['id'] for row in fill['rows'] if row['group_id'] == school.group.id] == [school.later.pk]
    counts = manager.get('/api/admin/dashboard/lesson-report-counts').json()
    assert counts == {'unfilled': fill['total'], 'missed': 1}
    assert not [row for row in unfilled_lessons() if row['group_id'] == school.group.id]

    resolved = manager.post(decision_url, school.decision, format='json')
    assert resolved.status_code == 200, resolved.json()
    school.later.refresh_from_db()
    held = api(school.teacher).post('/api/submitLesson', school.held_data(school.later), format='json')
    assert held.status_code == 200 and held.json()['success'], held.json()

    plan = manager.get(f'/api/admin/groups/{school.group.pk}/plan').json()
    assert not any(row['report_waiting'] for row in plan)
    assert any(row['status'] == 'cancelled' for row in plan)
    history_url = f'/api/admin/lessons?include_missed=1&group_id={school.group.pk}'
    history = manager.get(history_url + '&sort_dir=asc')
    assert history.status_code == 200, history.json()
    rows = history.json()['rows']
    assert [row['outcome'] for row in rows] == ['missed', 'held']
    assert [(row['present_count'], row['expected_count']) for row in rows] == [(0, 1), (1, 1)]
    GroupMembership.objects.filter(group=school.group).update(active=False)
    refreshed = manager.get(history_url + '&sort_dir=asc').json()['rows']
    assert refreshed[0]['expected_count'] == 1
    meeting_id = MissedLessonReport.objects.get(pk=report_id).meeting_id
    assert rows[0]['id'] == meeting_id and rows[0]['report_state'] == 'moved'
    assert meeting_id != rows[1]['id']
    detail = manager.get(f'/api/admin/dashboard/missed-meetings/{meeting_id}').json()
    assert detail['id'] == report_id and detail['meeting_id'] == meeting_id
    assert rows[0]['lesson_date'] == school.earlier.scheduled_date.isoformat()
    assert manager.get(history_url + '&filter[outcome]=missed').json()['total'] == 1
    assert manager.get(f'/api/admin/lessons?group_id={school.group.pk}').json()['total'] == 1
    assert manager.get(f'/api/admin/dashboard/missed-lessons/{report_id}').json()['state'] == 'moved'


def test_signal_search_and_manager_name(school):
    report_id, decision_url = submit_signal(school)
    manager = api(school.manager)
    url = '/api/admin/dashboard/missed-lessons'
    choices = manager.get(url, {'options': '1'}).json()
    assert [school.group.id, school.group.name] in choices['groups']
    assert school.teacher.teacher_id in [item[0] for item in choices['teachers']]
    filters = {'teacher_id': school.teacher.teacher_id, 'group_id': school.group.id, 'side': 'teacher'}
    assert manager.get(url, filters).json()['total'] == 1
    for key, value in [('side', 'client'), ('group_id', 99999999), ('teacher_id', 99999999)]:
        assert manager.get(url, {**filters, key: value}).json()['total'] == 0
    school.manager.full_name = 'Мария Соколова'
    school.manager.save(update_fields=['full_name'])
    assert manager.post(decision_url, school.decision, format='json').status_code == 200
    processed = {**filters, 'state': 'processed', 'decision': 'moved'}
    row, = manager.get(url, processed).json()['rows']
    assert row['id'] == report_id and row['resolved_by'] == 'Мария Соколова'
    assert manager.get(url, {**processed, 'decision': 'cancelled'}).json()['total'] == 0
    assert manager.get(url, {**processed, 'decision': 'withdrawn'}).json()['total'] == 0
    assert manager.get(url, {'decision': 'invalid'}).status_code == 400


def test_concurrent_signal_retries_create_single_report(school):
    with ThreadPoolExecutor(max_workers=1) as pool:
        with transaction.atomic():
            pk, _ = submit_signal(school)
            other = concurrent_request(pool, school.teacher, school.missed_url, school.missed_data)
        status, response = other.result(timeout=10)
    assert status == 200 and response['id'] == pk
    assert MissedLessonReport.objects.filter(group=school.group).count() == 1


def test_changed_slot_can_be_reviewed_and_withdrawn(school):
    pk, url = submit_signal(school)
    manager = api(school.manager)
    school.earlier.scheduled_time = time(9)
    school.earlier.save(update_fields=['scheduled_time'])
    teacher = api(school.teacher)
    changed = dict(school.missed_data, expected=missed_lessons.snapshot(school.earlier))
    assert teacher.post(school.missed_url, changed, format='json').status_code == 409
    held = teacher.post('/api/submitLesson', school.held_data(school.earlier), format='json')
    assert held.status_code == 409
    assert manager.get(f'/api/admin/dashboard/missed-lessons/{pk}').json()['needs_review']
    assert manager.post(url, school.decision, format='json').status_code == 409
    assert manager.post(url, {'action': 'withdraw', 'note': 'Исправлено расписание'},
                        format='json').status_code == 200
    school.earlier.refresh_from_db()
    assert school.earlier.scheduled_time == time(9)
    assert MissedLessonReport.objects.get(pk=pk).state == 'withdrawn'
    assert not LessonCancellation.objects.filter(group=school.group).exists()


def test_legacy_submit_checks_substitution_start_and_roster(school, monkeypatch):
    teacher = api(school.teacher)
    body = school.held_data(school.earlier)
    body.pop('expected')
    body.pop('plannedLessonId')
    other = Teacher.objects.create(name='Преподаватель по замене', created_at=msk_now())
    school.earlier.substitute_teacher = other
    school.earlier.save(update_fields=['substitute_teacher'])
    assert teacher.post('/api/submitLesson', body, format='json').status_code == 403
    school.earlier.substitute_teacher = None
    school.earlier.save(update_fields=['substitute_teacher'])
    attendance = body['students']
    duplicate = dict(body, students=[*attendance, {'name': attendance[0]['name'], 'present': True}])
    assert teacher.post('/api/submitLesson', duplicate, format='json').status_code == 409
    school.earlier.scheduled_date = msk_now().date()
    school.earlier.save(update_fields=['scheduled_date'])
    monkeypatch.setattr('apps.teacher_spa.services.msk_now', lambda: msk_now().replace(hour=9))
    body['date'] = school.earlier.scheduled_date.isoformat()
    result = teacher.post('/api/submitLesson', body, format='json')
    assert 'ещё не наступило' in result.json()['error']
    assert not Lesson.objects.filter(group=school.group).exists()


def test_open_report_blocks_admin_creation_even_if_number_or_date_differs(school):
    _, decision = submit_signal(school)
    admin = Account.objects.create(role='admin', email='review-admin@example.test')
    client = api(admin)
    course = school.earlier
    body = {
        'lesson_date': course.scheduled_date.isoformat(), 'group_id': school.group.id,
        'teacher_id': course.teacher_id, 'lesson_number': float(course.lesson_number),
        'lesson_duration_minutes': 60, 'attendance': [{
            'student_id': school.held_data(course)['students'][0]['id'], 'present': True,
        }],
    }
    for changes in ({}, {'lesson_number': 99}, {'lesson_date': school.later.scheduled_date.isoformat()}):
        response = client.post('/api/admin/lessons', {**body, **changes}, format='json')
        assert response.status_code == 409, response.json()
    assert not Lesson.objects.filter(group=school.group).exists()
    assert api(school.teacher).post(decision, school.decision, format='json').status_code == 403


def test_late_report_after_withdrawal_is_charged_once(school):
    from apps.payroll import repository, services
    from apps.payroll.models import PayRateVersion, Payroll
    from apps.payroll.recalc import recalculate
    from apps.teachers.stats import payroll_for_month

    day = school.earlier.scheduled_date
    month = day.strftime('%Y-%m')
    teacher_id = school.teacher.teacher_id
    PayRateVersion.objects.create(effective_from=day, group_rate=300, individual_rate=500,
                                  cancel_mode='fixed', cancel_value=0,
                                  penalty_enabled=True, penalty_mode='per_student', penalty_amount='65.50')
    pk, url = submit_signal(school)
    assert submit_signal(school)[0] == pk
    assert repository.payroll_summary(teacher_id, day, day)[0]['sum_penalty'] == 40
    assert payroll_for_month(teacher_id, month)['penalty'] == 40
    assert float(services.my_payroll_month(teacher_id, month)['totals']['net']) == -40
    entries = list(repository.payroll_entries(filters={'teacher_id': teacher_id}))
    assert len(entries) == 1 and entries[0]['e_penalty'] == 40
    manager = api(school.manager)
    assert manager.post(url, {'action': 'withdraw', 'note': 'Встреча проведена'}, format='json').status_code == 200
    teacher = api(school.teacher)
    assert not repository.payroll_summary(teacher_id=teacher_id)
    data = school.held_data(school.earlier)
    result = teacher.post('/api/submitLesson', data, format='json')
    assert result.status_code == 200 and result.json()['success'], result.json()
    assert teacher.post('/api/submitLesson', data, format='json').status_code == 409
    assert manager.post(url, school.decision, format='json').status_code == 409
    fact = Lesson.objects.get(group=school.group)
    for _ in range(2):
        recalculate(lesson_ids=[fact.pk])
    payroll = Payroll.objects.get(lesson_id=fact.pk)
    assert payroll.payment == 500 and payroll.penalty == 65.5
    summary = repository.payroll_summary(teacher_id, day, day)[0]
    assert summary['sum_payment'] == 500 and summary['sum_penalty'] == 65.5
    assert payroll_for_month(teacher_id, month)['penalty'] == 65.5
    totals = services.my_payroll_month(teacher_id, month)['totals']
    assert float(totals['penalty']) == 65.5 and float(totals['net']) == 434.5
    assert teacher.get('/api/admin/payroll').status_code == 403
    assert manager.get('/api/admin/payroll/summary').status_code == 403
    assert teacher.get(f'/api/admin/dashboard/missed-lessons/{pk}').status_code == 403


@pytest.mark.parametrize('enabled, amount, expected', [(True, '57.25', '57.25'), (False, '40', '0'), (True, '0', '0')])
def test_missed_charge_after_manager_decision(school, enabled, amount, expected):
    from decimal import Decimal
    from apps.payroll.missed import late_penalty
    from apps.payroll.models import PayRateVersion
    from apps.payroll.repository import payroll_summary

    day = school.earlier.scheduled_date
    PayRateVersion.objects.create(effective_from=day, group_rate=300, individual_rate=500,
                                  cancel_mode='fixed', cancel_value=0, penalty_enabled=enabled,
                                  penalty_mode='per_student', missed_penalty_amount=amount)
    assert late_penalty(day, day) == 0
    _, url = submit_signal(school)
    assert api(school.manager).post(url, school.decision, format='json').status_code == 200
    rows = payroll_summary(school.teacher.teacher_id, day, day)
    assert sum(row['sum_penalty'] for row in rows) == Decimal(expected)
