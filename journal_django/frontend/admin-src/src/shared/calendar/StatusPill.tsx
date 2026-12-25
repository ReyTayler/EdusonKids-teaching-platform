/**
 * Статус-пилюля урока (tone-based, цвет только для смысла).
 *
 * AnyStatus объединяет старый /api/report ('notime' — доп. статус того
 * контракта) и новый /api/calendar+/plan (OccStatus). Union держим
 * самодостаточным (не импортируем из teacher-src/lib/types), чтобы
 * shared/calendar не тянул зависимость на teacher-src — см. types.ts.
 * Оригинальный компонент teacher-src/src/components/ui/StatusPill.tsx теперь
 * ре-экспортирует отсюда (используется MyLessonsPage/ReportPage — статусы
 * /api/report/lessons, календарём не являются).
 */
import { X } from 'lucide-react';

export type AnyStatus = 'done' | 'pending' | 'overdue' | 'notime' | 'cancelled' | 'moved' | 'missed';

const LABEL: Record<AnyStatus, string> = {
  done: 'Заполнено',
  overdue: 'Надо заполнить',
  pending: 'Ещё не было',
  notime: 'Без времени',
  cancelled: 'Отменён',
  moved: 'Перенесён',
  missed: 'Не был',
};

export function StatusPill({ status, label }: { status: AnyStatus; label?: string }) {
  return (
    <span className={`st st--${status}`}>
      {status === 'missed' ? <X size={12} aria-hidden /> : <span className="st-dot" />}
      {label ?? LABEL[status]}
    </span>
  );
}

export function MissedMark() {
  return <span className="cal-missed-mark" title="Не был" role="img" aria-label="Не был">
    <X size={12} aria-hidden />
  </span>;
}
