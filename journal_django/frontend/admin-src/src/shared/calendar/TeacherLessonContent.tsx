import type { Occurrence } from './types';
import { endTime } from './layout';

export function ReportMark({ occ }: { occ: Occurrence }) {
  if (occ.reportWaiting || (occ.status !== 'done' && occ.status !== 'overdue')) return null;
  const filled = occ.status === 'done';
  const label = filled ? 'Заполнено' : 'Не заполнено';
  return (
    <span role="img" aria-label={label} title={label} className={filled ? 'report-mark filled' : 'report-mark unfilled'}>
      <b aria-hidden>{filled ? '✓' : '!'}</b>
      <span>{label}</span>
    </span>
  );
}

export function TeacherLessonContent({ occ, showReport = false }: { occ: Occurrence; showReport?: boolean }) {
  return (
    <>
      <div className="week-info">
        <div className="lb-title">{occ.groupDisplay}</div>
        <div className="lb-meta">
          {occ.reportWaiting || occ.status === 'cancelled' || occ.status === 'moved' ? occ.label
            : occ.isExtra || occ.extraLessonId ? 'Доп. урок'
            : occ.lessonNumber != null ? `Урок ${occ.lessonNumber}` : null}
        </div>
      </div>
      <div className="week-clock">
        <strong>{occ.time ?? '—'}</strong>
        <span>{occ.time && endTime(occ.time, occ.durationMinutes ?? 60)}</span>
      </div>
      {showReport && <ReportMark occ={occ} />}
    </>
  );
}
