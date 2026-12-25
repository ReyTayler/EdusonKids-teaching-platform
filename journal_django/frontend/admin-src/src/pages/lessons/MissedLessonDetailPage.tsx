import './lesson-journal.css';
import { CalendarDays, MessageSquare, ArrowUpRight } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { DetailShell, EntityCard, type DetailField } from '../../components/detail/DetailShell';
import { EntityLink } from '../../components/EntityLink';
import { PageLoading } from '../../components/ui/Skeleton';
import { api } from '../../lib/api';
import { fmtDate, fmtDateTime } from '../../lib/format';
import { CANCELLATION_SIDE_LABELS } from '../../lib/labels';
import { meetingLabel, agreementLabels, stateLabels, type Report } from '../../lib/missedLessons';

const fields: DetailField<Report>[] = [
  { key: 'meeting_id', label: 'ID' },
  { key: 'date', label: 'Дата и время', cell: r => `${fmtDate(r.date)}, ${r.time} МСК` },
  { key: 'seq', label: 'Занятие', cell: meetingLabel },
  { key: 'group_name', label: 'Группа',
    cell: r => <EntityLink section="groups" id={r.group_id} text={r.group_name} /> },
  { key: 'teacher_name', label: 'Преподаватель' },
  { key: 'expected_count', label: 'Посещаемость',
    cell: r => r.expected_count == null ? '0 (число ожидаемых учеников неизвестно)' : `0 из ${r.expected_count}` },
];

const signalFields: DetailField<Report>[] = [
  { key: 'created_at', label: 'Получен', cell: r => fmtDateTime(r.created_at) },
  { key: 'state', label: 'Статус', cell: r => r.needs_review ? 'Требуется сверка' : stateLabels[r.state] },
  { key: 'side', label: 'По чьей причине', cell: r => CANCELLATION_SIDE_LABELS[r.side] },
  { key: 'comment', label: 'Пояснение преподавателя',
    cell: r => <span style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{r.comment}</span> },
  { key: 'agreement', label: 'Перенос согласован', cell: r => agreementLabels[r.agreement] },
];

export default function MissedLessonDetailPage() {
  const id = Number(useParams().id);
  const valid = Number.isSafeInteger(id) && id > 0;
  const { data: report, isLoading, isError } = useQuery({
    queryKey: ['missed-lessons', 'meeting', id],
    queryFn: () => api<Report>('GET', `/api/admin/dashboard/missed-meetings/${id}`),
    enabled: valid,
  });
  if (isLoading) return <PageLoading />;
  if (isError || !report) return (
    <div className="detail__section">
      <p role="alert">Не удалось загрузить данные непроведённого урока.</p>
      <Link to="/admin/lessons">Вернуться к урокам</Link>
    </div>
  );

  const details = [...signalFields];
  if (report.student_name) details.unshift({ key: 'student_name', label: 'Ученик' });
  if (report.source_lesson_id) details.push({
    key: 'source_lesson_id', label: 'Исходный пропуск',
    cell: r => <Link to={`/admin/lessons/${r.source_lesson_id}`}>Урок {r.source_lesson_id}</Link>,
  });
  if (report.proposed_date) details.push({
    key: 'proposed_date', label: 'Предложенное время',
    cell: r => r.proposed_date && [fmtDate(r.proposed_date), r.proposed_time && `${r.proposed_time.slice(0, 5)} МСК`].filter(Boolean).join(', '),
  });
  if (report.target_date) details.push({
    key: 'target_date', label: 'Новая встреча',
    cell: r => r.target_date && [fmtDate(r.target_date), r.target_time && `${r.target_time.slice(0, 5)} МСК`].filter(Boolean).join(', '),
  });
  if (report.resolution_note) details.push({ key: 'resolution_note', label: 'Комментарий менеджера' });
  if (report.resolved_at) details.push({
    key: 'resolved_at', label: 'Кто и когда принял решение',
    cell: r => r.resolved_at && [r.resolved_by, fmtDateTime(r.resolved_at)].filter(Boolean).join(' · '),
  });

  return (
    <DetailShell title={`Урок ${fmtDate(report.date)} · ${report.group_name}`}
      subtitle={`${meetingLabel(report)} · ${report.teacher_name} · Не проведён`}
      row={report} fields={fields} cardTitle="Данные урока"
      backTo="/admin/lessons" parentLabel="Уроки" hideCard
      customHero={<header className="lj-title"><div>
        <h2>Урок {fmtDate(report.date)} · {report.group_name}</h2>
        <p>{meetingLabel(report)}　·　{report.teacher_name}</p>
      </div><span className="lj-absent">Не проведён</span></header>}>
      <div className="lesson-journal">
        <div className="journal-side">
          <section className="journal-panel">
            <h3><CalendarDays />Данные урока</h3>
            <dl>{[fields[4], fields[3], fields[1], fields[5], fields[0]].map(f =>
              <div key={f.key}><dt>{f.label}</dt><dd>{f.cell ? f.cell(report) : String(report[f.key as keyof Report])}</dd></div>)}</dl>
          </section>
        </div>
        <section className="journal-panel">
          <div className="lj-signal-heading">
            <h3><MessageSquare />Сигнал преподавателя</h3>
            {report.id > 0 && (
              <Link className="btn-primary" to={`/admin/dashboard?tab=missed&report=${report.id}`}>Открыть сигнал <ArrowUpRight size={16} /></Link>
            )}
          </div>
          <EntityCard title="Сведения о сигнале" row={report} fields={details} collapsible={false} />
        </section>
      </div>
    </DetailShell>
  );
}
