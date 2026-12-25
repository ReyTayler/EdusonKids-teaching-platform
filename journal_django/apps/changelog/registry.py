"""
Реестр трекаемых моделей журнала изменений.

Единственный источник знания «какие модели в журнале, как их зовут в API,
можно ли откатывать, чем идентифицируется строка и в каком порядке
восстанавливать по FK».

topo-порядок: родители раньше детей (для re-insert при откате delete).
identity: attname-поля, однозначно идентифицирующие строку. По умолчанию
('id',); у lesson_attendance реальный PK составной (lesson_id, student_id) —
Django-модель помечает lesson как primary_key, поэтому pgh_obj_id там
НЕ уникален per-row и для отката используется identity.
"""
from __future__ import annotations

from dataclasses import dataclass

from django.apps import apps


@dataclass(frozen=True)
class TrackedModel:
    entity: str                        # ключ сущности для API/фронта
    revertable: bool
    topo: int                          # меньше = раньше вставлять при восстановлении
    identity: tuple[str, ...] = ('id',)


# Порядок topo: справочники → группы/ученики → членства/план → уроки → факты.
TRACKED: dict[str, TrackedModel] = {
    'directions.Direction':           TrackedModel('direction', True, 10),
    'teachers.Teacher':               TrackedModel('teacher', True, 10),
    'students.Student':               TrackedModel('student', True, 10),
    'discounts.Discount':             TrackedModel('discount', True, 10),
    'accounts.Account':               TrackedModel('account', False, 15),
    # Привязка «преподаватель ↔ Telegram-аккаунт» — не доменные данные, а канал
    # связи. Откат смысла не имеет: восстановление удалённой строки не вернёт
    # согласие человека получать сообщения, поэтому revertable=False.
    # Общешкольный выключатель рассылки: откат бессмысленен (это не данные,
    # а состояние сервиса), но кто и когда выключил — знать нужно.
    'notifications.NotificationSettings': TrackedModel('notification_settings', False, 15),
    'notifications.TelegramRecipient': TrackedModel('telegram_recipient', False, 15),
    # Правило «ссылка на запись обязательна» и исключения из него (спека
    # 2026-11-16): настройка, а не доменные данные — откат запрещён (правит только
    # superadmin со страницы «Настройки»), но кто и когда менял, видно. Ссылки
    # исключений — после групп (20) и преподавателей (10).
    'lessons.RecordUrlRule':          TrackedModel('record_url_rule', False, 15),
    'lessons.RecordUrlRuleTeacher':   TrackedModel('record_url_rule_teacher', False, 25),
    'lessons.RecordUrlRuleGroup':     TrackedModel('record_url_rule_group', False, 25),
    'groups.Group':                   TrackedModel('group', True, 20),
    'groups.GroupScheduleSlot':       TrackedModel('schedule_slot', True, 30),
    'memberships.GroupMembership':    TrackedModel('membership', True, 30),
    'scheduling.PlannedLesson':       TrackedModel('planned_lesson', True, 30),
    'scheduling.MissedLessonReport':  TrackedModel('missed_lesson_report', False, 35),
    'lessons.Lesson':                 TrackedModel('lesson', True, 40),
    'lessons.LessonAttendance':       TrackedModel('attendance', True, 50,
                                                   identity=('lesson_id', 'student_id')),
    # Пометка «неоплачиваемый пропуск» на слот. Трекинг добавлен, когда действие
    # перестали писать в журнал ИБ (log_event) — иначе следа не осталось бы вовсе.
    'lessons.LessonSkip':             TrackedModel('lesson_skip', True, 50),
    # Пер-ученик модель раздела доп.уроков (заменила групповые
    # ExtraLessonAssignment+ExtraLessonParticipant, удалённые на cutover Фазы 1a).
    # @pghistory.track на модели требует записи в реестре — иначе
    # test_registry_covers_all_tracked_models падает.
    'extra_lessons.AbsenceResolution':      TrackedModel('absence_resolution', True, 45),
    # Отзыв преподавателя по уроку (Eduson). topo после групп (20) и уроков (40):
    # при откате удаления сначала встают группа и урок, потом сам отзыв.
    'feedback.LessonFeedback':        TrackedModel('lesson_feedback', True, 50),
    'payments.Payment':               TrackedModel('payment', True, 50),
    'payroll.Payroll':                TrackedModel('payroll', True, 50),
    # «Мотивация» (спека 2026-10-20): ставки школы → ставки направлений версии;
    # персональные ставки после групп (20); начисление за отмену — после маркера
    # отмены (planned_lesson, 30), как Payroll после урока.
    # Ставки НЕ откатываются (решение координатора 2026-10-22): откат вернул бы
    # прошлые параметры задним числом мимо правил §8 («изменения ставок не
    # меняют прошлое») и мимо прав — откатывает admin, а ставки правит только
    # superadmin; пересчёт начислений откат к тому же не запускает. История
    # остаётся видна, изменить ставку — только через «Мотивацию».
    'payroll.PayRateVersion':         TrackedModel('pay_rate_version', False, 10),
    'payroll.PayRateDirection':       TrackedModel('pay_rate_direction', False, 15),
    'payroll.PersonalRate':           TrackedModel('personal_rate', False, 30),
    # Период персональной ставки (поправка §8) — после самой ставки (30).
    'payroll.PersonalRateTerm':       TrackedModel('personal_rate_term', False, 35),
    'payroll.CancellationPay':        TrackedModel('cancellation_pay', True, 50),
    # Отмены уроков (спека 2026-10-23). Справочник и записи не откатываются:
    # запись — снимок решения о деньгах преподавателя, справочник правит только
    # superadmin (как ставки). Следствие: операция plan.cancel (с записью)
    # больше не откатывается (решение В4). Запись — после справочника (10) и
    # маркера (planned_lesson, 30).
    'cancellations.CancellationReason': TrackedModel('cancellation_reason', False, 10),
    'cancellations.LessonCancellation': TrackedModel('lesson_cancellation', False, 35),
    # renewals: справочники воронки → сделки → активность (лог, не откатываем)
    'renewals.RenewalPipeline':       TrackedModel('renewal_pipeline', True, 20),
    'renewals.RenewalStage':          TrackedModel('renewal_stage', True, 25),
    'renewals.RenewalDeal':           TrackedModel('renewal_deal', True, 35),
    'renewals.RenewalActivity':       TrackedModel('renewal_activity', False, 55),
    # Раздел «Задачи» (спека 2026-08-24). Лента активности неоткатываема —
    # это лог, восстанавливать в нём нечего.
    'taskboard.TaskBoard':    TrackedModel('task_board', True, 10),
    'taskboard.TaskStage':    TrackedModel('task_stage', True, 20),
    # Откат удаления карточки восстановит её поля, но НЕ исполнителей: связь m2m
    # идёт через автогенерируемую task_assignee, которую pghistory не трекает, а
    # revert восстанавливает только собственные поля модели. Смена набора
    # отдельно пишется в TaskActivity (kind='assign').
    'taskboard.Task':         TrackedModel('task', True, 30),
    'taskboard.TaskActivity': TrackedModel('task_activity', False, 40),
    # График работы преподавателя: шаблон и исключения перезаписываются целиком
    # по дню — построчный откат собрал бы несогласованный день, поэтому только след.
    'availability.AvailabilityRule':     TrackedModel('availability_rule', False, 20),
    'availability.AvailabilityOverride': TrackedModel('availability_override', False, 20),
}


def event_model(model_label: str):
    """'groups.Group' → класс GroupEvent (авто-генерируется pghistory)."""
    app_label, model_name = model_label.split('.')
    return apps.get_model(app_label, f'{model_name}Event')


def tracked_model(model_label: str):
    """'groups.Group' → класс Group."""
    app_label, model_name = model_label.split('.')
    return apps.get_model(app_label, model_name)


def entity_of(model_label: str) -> str | None:
    """'groups.Group' → 'group'; None для нетрекаемых меток."""
    cfg = TRACKED.get(model_label)
    return cfg.entity if cfg else None


def model_label_for_entity(entity: str) -> str | None:
    """'group' → 'groups.Group'; None, если сущность неизвестна."""
    return next(
        (ml for ml, cfg in TRACKED.items() if cfg.entity == entity),
        None,
    )
