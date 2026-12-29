import { OpenLabel } from '../../components/table/RowOpenButton';
import { useState } from 'react';
import { Flame, CalendarDays, Users, GraduationCap, UserCheck, CalendarCheck, MessageSquare, Clock3, Ban, CalendarClock, RotateCcw } from 'lucide-react';
import { missedFilters } from './MissedSearch';
import { useSearchParams } from 'react-router-dom';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError, extractErrorDetail } from '../../lib/api';
import { fmtDate, fmtDateTime, todayMSK } from '../../lib/format';
import { CANCELLATION_SIDE_LABELS } from '../../lib/labels';
import { meetingLabel, agreementLabels, endpoint, stateLabels, type Report } from '../../lib/missedLessons';
import type { Paginated } from '../../lib/types';
import { useCancellationReasons } from '../../hooks/useCancellationReasons';
import { groupPlanKey } from '../../hooks/useGroupPlanCalendar';
import { groupCancellationsKey } from '../../hooks/useGroupCancellations';
import { DataTable, type Column } from '../../components/table/DataTable';
import { Button } from '../../components/ui/Button';
import { Dialog } from '../../components/ui/Dialog';
import { Field } from '../../components/form/Field';
import { DateInput } from '../../components/form/DateInput';
import { TimeInput } from '../../components/form/TimeInput';
import { SelectInput } from '../../components/form/SelectInput';
import { Textarea } from '../../components/form/Textarea';

type Action = 'cancel' | 'move' | 'withdraw' | 'burn';
const columns: Column<Report>[] = [
  { key: 'group_name', label: 'Группа или индивидуальный курс', sortable: false,
    cell: (row) => row.student_name
      ? <>{row.group_name}<br /><strong>{row.student_name}</strong></> : row.group_name },
  { key: 'seq', label: 'Урок', sortable: false,
    cell: (row) => `${meetingLabel(row)} · ${fmtDate(row.date)}, ${row.time}` },
  { key: 'teacher_name', label: 'Преподаватель', sortable: false },
  { key: 'comment', label: 'Причина', sortable: false,
    cell: (row) => <span title={row.comment}>{CANCELLATION_SIDE_LABELS[row.side]} · {row.comment.slice(0, 100)}{row.comment.length > 100 ? '…' : ''}</span> },
  { key: 'state', label: 'Статус', sortable: false,
    cell: (row) => row.needs_review ? 'Требуется сверка' : stateLabels[row.state] },
];

export default function MissedLessonsTab() {
  const [params, setParams] = useSearchParams();
  const filters = new URLSearchParams(missedFilters(params)).toString();
  const history = params.get('missed_queue') === 'processed' || params.has('missed_decision');
  function setHistory(processed: boolean) {
    const next = new URLSearchParams(params);
    if (processed) next.set('missed_queue', 'processed');
    else {
      next.delete('missed_queue');
      next.delete('missed_decision');
    }
    setParams(next, { replace: true });
  }
  return <MissedQueue key={filters + history} filters={filters} history={history} setHistory={setHistory} />;
}

function MissedQueue({ filters, history, setHistory }: {
  filters: string; history: boolean; setHistory: (processed: boolean) => void;
}) {
  const [params, setParams] = useSearchParams();
  const requestedId = Number(params.get('report'));
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(30);
  const [selected, setSelected] = useState<Report | null>(null);
  const detail = useQuery({
    queryKey: ['missed-lessons', 'detail', requestedId],
    queryFn: () => api<Report>('GET', `${endpoint}/${requestedId}`),
    enabled: Number.isSafeInteger(requestedId) && requestedId > 0,
  });
  const report = selected ?? detail.data;
  function closeReport() {
    setSelected(null);
    if (params.has('report')) {
      const next = new URLSearchParams(params);
      next.delete('report');
      setParams(next, { replace: true });
    }
  }
  const query = useQuery({
    queryKey: ['missed-lessons', history, filters, page, pageSize],
    queryFn: () => api<Paginated<Report> & { open_total: number }>(
      'GET', `${endpoint}?state=${history ? 'processed' : 'open'}&page=${page}&page_size=${pageSize}&${filters}`,
    ),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <div className="segmented" role="group" aria-label="Состояние сигналов">
        <button type="button" className={history ? 'segmented__btn' : 'segmented__btn is-active'} aria-pressed={!history} onClick={() => { setHistory(false); setPage(1); }}>
          К решению
        </button>
        <button type="button" className={history ? 'segmented__btn is-active' : 'segmented__btn'} aria-pressed={history} onClick={() => { setHistory(true); setPage(1); }}>Обработаны</button>
      </div>
      {query.isError ? (
        <div className="cal-error">Не удалось загрузить сигналы. <Button onClick={() => {
          if (page === 1) void query.refetch();
          else setPage(1);
        }}>Повторить</Button></div>
      ) : (
        <DataTable<Report>
          title={history ? 'Обработанные сигналы' : 'Сигналы о несостоявшихся уроках'}
          columns={columns} data={query.data?.rows ?? []} isLoading={query.isFetching}
          rowKey={(row) => row.id}
          rowAction={(row) => <button type="button" className="btn-open" aria-label={`Открыть сигнал по встрече ${meetingLabel(row)}, ${row.group_name}`}
            onClick={(event) => { event.stopPropagation(); setSelected(row); }}><OpenLabel /></button>}
          serverPagination={{
            page, pageSize, total: query.data?.total ?? 0, sortBy: '', sortDir: 'asc', filters: {},
            onPageChange: setPage, onPageSizeChange: (size) => { setPageSize(size); setPage(1); },
            onSortChange: () => {}, onFiltersChange: () => {},
          }}
        />
      )}
      {requestedId > 0 && detail.isError && <div className="cal-error" role="alert">
        Не удалось открыть сигнал. <Button onClick={closeReport}>Закрыть</Button>
      </div>}
      {report && <ReportDialog
        key={report.id}
        report={report} onClose={closeReport}
        onResolved={() => { closeReport(); setPage(1); }}
      />}
    </>
  );
}

function ReportDialog({ report, onClose, onResolved }: { report: Report; onClose: () => void; onResolved: () => void }) {
  const [action, setAction] = useState<Action | null>(null);
  const [reason, setReason] = useState('');
  const [notified, setNotified] = useState('');
  const [date, setDate] = useState(report.proposed_date ?? '');
  const [time, setTime] = useState((report.proposed_time ?? report.time).slice(0, 5));
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [alreadyResolved, setAlreadyResolved] = useState(false);
  const queryClient = useQueryClient();
  const reasonList = useCancellationReasons();
  const reasons = reasonList.data?.[report.side] ?? [];
  const individual = report.kind === 'makeup' || report.kind === 'extra';
  const decision = useMutation({
    mutationFn: () => api('POST', `${endpoint}/${report.id}/resolve`, individual || action === 'withdraw'
      ? { action, note, ...(action === 'move' ? { new_date: date, new_time: time } : {}) }
      : { action, reason_id: Number(reason), notified_on: notified || null,
          ...(action === 'move' ? { new_date: date, new_time: time } : {}) }),
    onSuccess: () => {
      for (const queryKey of [
        ['missed-lessons'], ['unfilled-lessons'], ['admin-calendar'], ['extra-lessons'], ['payroll'],
        ['students'], ['memberships'], ['calendar'], ['groups'], ['coverage'], ['teacher-stats'],
        ['lesson-report-counts'], ['registry', 'summary'], ['lessons'],
        groupPlanKey(report.group_id), groupCancellationsKey(report.group_id)]) {
        void queryClient.invalidateQueries({ queryKey });
      }
      onResolved();
    },
    onError: (err) => {
      setError(err instanceof ApiError ? extractErrorDetail(err.details) || err.message : 'Не удалось сохранить решение.');
      if (err instanceof ApiError && err.status === 409) {
        setAlreadyResolved(err.code === 'missed_report_resolved');
        void queryClient.invalidateQueries({ queryKey: ['missed-lessons'] });
      }
    },
  });
  const choose = (next: Action) => { setError(''); setAction(next); };
  const canSave = action != null && (!report.needs_review || action === 'withdraw') && (action !== 'move' || (!!date && !!time)) &&
    (individual || action === 'withdraw' ? !!note.trim()
      : reasons.some(item => String(item.id) === reason) && (report.side !== 'client' || !!notified));

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !decision.isPending) onClose(); }}
      title={`${report.group_name} · ${meetingLabel(report)}`}
      footer={<>
        <Button onClick={onClose} disabled={decision.isPending}>Закрыть</Button>
        {action && !alreadyResolved && <Button variant="primary" disabled={!canSave || decision.isPending} onClick={() => decision.mutate()}>
          {decision.isPending ? 'Сохраняем…' : action === 'burn' ? 'Подтвердить списание' : 'Подтвердить решение'}
        </Button>}
      </>}>
      <div className="modal-form">
        <section className="signal-summary field--full" aria-label="Сведения об уроке">
          {individual && <div className="signal-line"><Users size={16} aria-hidden />
            <strong>{report.student_name}</strong>
            {report.source_lesson_id && <a href={`/admin/lessons/${report.source_lesson_id}`}>Пропущенный урок {report.source_lesson_id}</a>}
          </div>}
          <div className="signal-facts">
            <div className="signal-fact">
              <CalendarDays aria-hidden="true" />
              <div><span>Исходная встреча</span><strong>{fmtDate(report.date)} · {report.time} МСК</strong></div>
            </div>
            <div className="signal-fact">
              <Users aria-hidden="true" />
              <div><span>Было на уроке</span><strong>{report.expected_count == null ? '0 · план неизвестен' : `0 из ${report.expected_count}`}</strong></div>
            </div>
          </div>
          <div className="signal-line"><GraduationCap aria-hidden="true" />{report.teacher_name}</div>
          <div className="missed-reason">
            <div className="missed-reason__side"><MessageSquare size={15} aria-hidden="true" />
              Причина со стороны {report.side === 'teacher' ? 'преподавателя' : 'клиента'}
            </div>
            <p className="missed-reason__comment">{report.comment}</p>
          </div>
          <div className="signal-line"><CalendarCheck aria-hidden="true" />
            <span>Перенос согласован: <strong>{agreementLabels[report.agreement]}</strong>
              {report.proposed_date && <> · {fmtDate(report.proposed_date)}{report.proposed_time && `, ${report.proposed_time.slice(0, 5)} МСК`}</>}
            </span>
          </div>
          {report.state !== 'open' && <section className="signal-result">
            <strong className="signal-outcome">{stateLabels[report.state]}</strong>
            {report.target_date && <div className="signal-line"><CalendarClock aria-hidden="true" />
              Новая встреча: {fmtDate(report.target_date)}{report.target_time && `, ${report.target_time.slice(0, 5)} МСК`}
            </div>}
            {report.resolution_note && <p className="signal-note">{report.resolution_note}</p>}
            <div className="signal-line"><UserCheck aria-hidden="true" />
              <span>Обработал: <strong>{report.resolved_by || 'Имя не указано'}</strong></span>
            </div>
            {report.resolved_at && <div className="signal-line"><Clock3 aria-hidden="true" />{fmtDateTime(report.resolved_at)}</div>}
          </section>}
        </section>
        {report.needs_review && <Field label="Требуется сверка" full>
          Исходная встреча изменилась. Сверьте план в <a href={`/admin/groups/${report.group_id}?tab=schedule`}>карточке группы</a>.
        </Field>}
        {report.state === 'open' && !alreadyResolved && <>
          <Field label="Решение менеджера" full>
            <div className="missed-actions">
              {!report.needs_review && <>
                {report.kind === 'makeup' ? (
                  <Button className="missed-action missed-action--burn" iconLeft={<Flame size={16} aria-hidden />}
                    aria-pressed={action === 'burn'} onClick={() => choose('burn')}>Сжечь</Button>
                ) : (<Button className="missed-action missed-action--cancel" iconLeft={<Ban size={15} aria-hidden />}
                  aria-pressed={action === 'cancel'} onClick={() => choose('cancel')}>Отменить</Button>)}
                <Button className="missed-action missed-action--move" iconLeft={<CalendarClock size={15} aria-hidden />}
                  aria-pressed={action === 'move'} onClick={() => choose('move')}>Перенести</Button>
              </>}
              <Button className="missed-action missed-action--withdraw" iconLeft={<RotateCcw size={15} aria-hidden />}
                aria-pressed={action === 'withdraw'} onClick={() => choose('withdraw')}>Отозвать сигнал</Button>
            </div>
          </Field>
          {action && (!report.needs_review || action === 'withdraw') && <>
            {individual || action === 'withdraw' ? <>
              {action === 'burn' && <div className="signal-burn field--full" role="alert">
                <Flame size={18} aria-hidden />
                <span>После подтверждения с баланса ученика спишется объём исходного пропуска.
                  Отработка закроется. За сгорание преподавателю начислят 0 ₽.</span>
              </div>}
              {individual && action === 'cancel' && <Field label="После отмены" full>
                Назначение исчезнет из календаря. Сведения о встрече останутся в истории.
              </Field>}
              <Field label={action === 'withdraw' ? 'Причина отзыва' : 'Причина решения'} full required>
                <Textarea aria-label={action === 'withdraw' ? 'Причина отзыва' : 'Причина решения'} value={note}
                  onChange={event => setNote(event.target.value)} maxLength={1000} />
              </Field>
            </> : <>
              {action === 'cancel' && <Field label="После отмены" full>Занятие будет поставлено в конец курса.</Field>}
              <Field label="Причина из справочника" full required>
                <SelectInput aria-label="Причина из справочника" value={reason} onChange={(event) => setReason(event.target.value)}
                  options={[{ value: '', label: reasonList.isError ? 'Не удалось загрузить справочник' : 'Выберите причину' },
                    ...reasons.map((item) => ({ value: String(item.id), label: item.name }))]} />
              </Field>
              {report.side === 'client' && <Field label="Когда сообщили об отмене" full required>
                <DateInput aria-label="Когда сообщили об отмене" value={notified} max={todayMSK()}
                  onChange={(event) => setNotified(event.target.value)} />
              </Field>}
            </>}
            {action === 'move' && <>
              <Field label="Новая дата" required>
                <DateInput aria-label="Новая дата" value={date} min={todayMSK()}
                  onChange={(event) => setDate(event.target.value)} />
              </Field>
              <Field label="Новое время (МСК)" required>
                <TimeInput value={time} onChange={(event) => setTime(event.target.value)} />
              </Field>
            </>}
          </>}
        </>}
        {error && <div className="cal-error field--full" role="alert">{error}</div>}
      </div>
    </Dialog>
  );
}
