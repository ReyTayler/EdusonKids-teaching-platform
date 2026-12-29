"""
Model for scheduling — materialize-on-write плановые занятия.

Таблица:
  planned_lessons  — источник правды по датам/статусам/преподавателю конкретного
                     планового занятия (см. docs/lesson-scheduling.md).

managed=True поверх настоящей Django-миграции (apps/scheduling/migrations/0001_*).
Заменяет прежний compute-on-read из слотов + lesson_schedule_exceptions: строки —
источник правды, операции (перенос/отмена/доп.) мутируют их напрямую.

Конвенции проекта: half-lesson `lesson_number = seq * step` (45мин → step 0.5);
даты — чистый DateField/TimeField без TZ; «сейчас» по МСК (msk_now()).
"""
from __future__ import annotations

import pghistory
from django.conf import settings
from django.db import models

from apps.scheduling.occurrences import (
    CANCELLED, DONE, MOVED, OVERDUE, PENDING,
)

# Допустимые статусы планового занятия (константы из occurrences.py — единый
# источник, не хардкодим строки повторно).
STATUS_CHOICES = [PENDING, OVERDUE, DONE, CANCELLED, MOVED]


class MissedLessonState(models.TextChoices):
    OPEN = 'open', 'Ожидает решения'
    CANCELLED = 'cancelled', 'Отменён'
    MOVED = 'moved', 'Перенесён'
    BURNED = 'burned', 'Сожжён'
    WITHDRAWN = 'withdrawn', 'Отозван'


@pghistory.track(
    pghistory.InsertEvent(),
    pghistory.UpdateEvent(),
    pghistory.DeleteEvent(),
)
class PlannedLesson(models.Model):
    """
    Плановое занятие — материализованная строка расписания группы.

    Соответствует таблице `planned_lessons`.

    Курсовые строки имеют `seq` (1..N) и `lesson_number` (= seq * step); не-курсовые
    (доп. занятие `extra`, маркер отмены) — `seq=NULL` и `lesson_number=NULL`.
    Скоуп календаря — по `teacher_id` конкретного занятия (не по учителю группы):
    смена преподавателя переносит занятие в календарь нового препода.
    """

    id = models.AutoField(primary_key=True)
    group = models.ForeignKey(
        'groups.Group',
        on_delete=models.CASCADE,
        db_column='group_id',
        related_name='planned_lessons',
    )
    # Порядковый номер урока в курсе (1..N); NULL для extra / маркеров отмены.
    seq = models.IntegerField(null=True, blank=True)
    # seq * step (half-lesson); NULL для не-курсовых строк.
    lesson_number = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    scheduled_date = models.DateField()
    scheduled_time = models.TimeField()
    # Преподаватель конкретного занятия. По умолчанию = учитель группы; операции
    # переноса/смены могут его менять. Источник правды для скоупа календаря.
    teacher = models.ForeignKey(
        'teachers.Teacher',
        on_delete=models.DO_NOTHING,
        db_column='teacher_id',
        related_name='planned_lessons',
        null=True,
        blank=True,
    )
    # Разовая замена преподавателя НА ЭТУ ДАТУ (не путать с teacher — преподавателем
    # контента). Свойство конкретной календарной даты: при смене scheduled_date
    # строки (перекладка/отмена) обнуляется (замена «не едет» с контентом).
    # Эффективный преподаватель занятия = substitute_teacher или teacher.
    substitute_teacher = models.ForeignKey(
        'teachers.Teacher',
        on_delete=models.DO_NOTHING,
        db_column='substitute_teacher_id',
        related_name='substitute_planned_lessons',
        null=True,
        blank=True,
    )
    status = models.TextField(default=PENDING)
    # Связь план→факт (одна плановая строка ↔ максимум один урок).
    fact_lesson = models.ForeignKey(
        'lessons.Lesson',
        on_delete=models.SET_NULL,
        db_column='fact_lesson_id',
        related_name='planned_lesson',
        null=True,
        blank=True,
        unique=True,
    )
    # Отображение разового переноса: откуда/куда.
    moved_from_date = models.DateField(null=True, blank=True)
    moved_to_date = models.DateField(null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = True
        db_table = 'planned_lessons'
        indexes = [
            # Основной индекс для операций/плана группы (get_plan, link_facts, cancel).
            models.Index(fields=['group', 'scheduled_date'],
                         name='planned_lessons_group_date_idx'),
            # Скоуп календаря — по teacher_id (равенство) + окно дат. Отдельный
            # композитный индекс НЕ добавляем: Django уже создаёт db_index на FK
            # teacher (ForeignKey → db_index=True), а строк на одного преподавателя
            # немного (курсы ~десятки уроков на пару групп) — фильтр по дате в окне
            # поверх FK-индекса тривиален. См. шаг-5 отчёт.
            # Email-напоминания (apps/notifications/reminders.py) каждые 5–15 мин
            # выбирают ожидающие занятия по всей школе в окне дат/времени.
            # Частичный — только pending: прошедшие и отменённые строки копятся,
            # а в напоминаниях не участвуют.
            models.Index(fields=['scheduled_date', 'scheduled_time'],
                         name='planned_lessons_pending_dt_idx',
                         condition=models.Q(status='pending')),
        ]
        constraints = [
            # Одна строка на позицию курса (seq задан). extra/маркеры (seq NULL)
            # не участвуют в ограничении.
            models.UniqueConstraint(
                fields=['group', 'seq'],
                condition=models.Q(seq__isnull=False),
                name='planned_lessons_group_seq_key',
            ),
            models.CheckConstraint(
                name='planned_lessons_status_check',
                condition=models.Q(status__in=STATUS_CHOICES),
            ),
            # Курсовые строки (seq задан) обязаны иметь lesson_number; не-курсовые
            # (seq NULL) — обязаны иметь lesson_number NULL. Оба заданы ⟺ оба NULL.
            models.CheckConstraint(
                name='planned_lessons_seq_number_together_check',
                condition=(
                    models.Q(seq__isnull=True, lesson_number__isnull=True)
                    | models.Q(seq__isnull=False, lesson_number__isnull=False)
                ),
            ),
        ]


@pghistory.track(
    pghistory.InsertEvent(), pghistory.UpdateEvent(), pghistory.DeleteEvent(),
    exclude=['planned_lesson'],
)
class MissedLessonReport(models.Model):
    """Учительский отчёт о встрече, которую должен обработать менеджер."""

    group = models.ForeignKey('groups.Group', on_delete=models.PROTECT)
    planned_lesson = models.ForeignKey(PlannedLesson, null=True, on_delete=models.SET_NULL)
    teacher = models.ForeignKey('teachers.Teacher', on_delete=models.PROTECT)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+',
    )
    # Общая последовательность с проведёнными уроками, включая переносы.
    meeting_id = models.IntegerField(
        unique=True, editable=False,
        db_default=models.expressions.RawSQL("nextval(pg_get_serial_sequence('lessons', 'id'))", []),
    )
    # Снимок назначения: отмена занятия сверх курса удаляет его из расписания.
    assignment_id = models.PositiveIntegerField(null=True)
    kind = models.CharField(max_length=12, default='course')
    student = models.ForeignKey('students.Student', null=True, on_delete=models.PROTECT)
    source_lesson_id = models.PositiveIntegerField(null=True)
    late_penalty = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    expected_count = models.PositiveIntegerField(null=True)
    original_date = models.DateField()
    original_time = models.TimeField()
    seq = models.PositiveIntegerField(null=True)
    lesson_number = models.DecimalField(max_digits=5, decimal_places=1, null=True)
    side = models.CharField(max_length=16)
    comment = models.CharField(max_length=1000)
    agreement = models.CharField(max_length=12)
    proposed_date = models.DateField(null=True)
    proposed_time = models.TimeField(null=True)
    state = models.CharField(max_length=12, choices=MissedLessonState.choices,
                             default=MissedLessonState.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+',
    )
    resolved_at = models.DateTimeField(null=True)
    resolution_note = models.CharField(max_length=1000, blank=True)
    cancellation = models.ForeignKey(
        'cancellations.LessonCancellation', null=True, on_delete=models.SET_NULL,
    )
    target_date = models.DateField(null=True)
    target_time = models.TimeField(null=True)

    class Meta:
        db_table = 'missed_lesson_reports'
        indexes = [models.Index(fields=['state', 'created_at', 'id'], name='missed_lesson_queue_idx')]
        constraints = [
            models.UniqueConstraint(
                fields=['assignment_id'],
                condition=models.Q(state=MissedLessonState.OPEN, assignment_id__isnull=False),
                name='missed_open_assignment_uq',
            ),
            models.UniqueConstraint(
                fields=['group', 'original_date', 'original_time'],
                condition=models.Q(state=MissedLessonState.OPEN, assignment_id__isnull=True), name='missed_lesson_open_slot_uq',
            ),
        ]
