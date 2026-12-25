import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError, extractErrorDetail } from '@shared/lib/api';
import { useToast } from '@shared/components/ui/Toast';
import { Field } from '@shared/components/form/Field';
import { SelectInput } from '@shared/components/form/SelectInput';
import { Textarea } from '@shared/components/form/Textarea';
import { DateInput } from '@shared/components/form/DateInput';
import { TimeInput } from '@shared/components/form/TimeInput';
import { ExtraLessonRecordModal } from './ExtraLessonRecordModal';
import { LessonForm } from './LessonForm';
import { Modal } from '../ui/Modal';
import { useGroupData } from '../../hooks/useGroupData';
import type { Occurrence, PlannedReportSnapshot } from '../../lib/types';

type CourseSnapshot = PlannedReportSnapshot & { id: number };
type AssignmentSnapshot = Pick<PlannedReportSnapshot, 'date' | 'time' | 'teacherId'> & {
  id: number;
  studentId: number;
  groupId: number;
  sourceLessonId: number | null;
  studentName: string;
  groupName: string;
  kind: 'makeup' | 'extra';
};
type Snapshot = CourseSnapshot | AssignmentSnapshot;
interface ReportStatus {
  lesson: Snapshot;
  waiting: boolean;
  done: boolean;
  available: boolean;
  blocker: null | {
    id: number | null;
    seq: number;
    date: string;
    time: string;
    teacherId: number;
    teacherName?: string | null;
    kind: 'waiting' | 'unfilled';
  };
}

const sideOptions = [
  { value: '', label: 'Выберите' },
  { value: 'client', label: 'Клиент' },
  { value: 'teacher', label: 'Преподаватель' },
];
const agreementOptions = [
  { value: '', label: 'Выберите' },
  { value: 'yes', label: 'Да' },
  { value: 'no', label: 'Нет' },
  { value: 'discussing', label: 'Обсуждаем' },
];

export function LessonReportModal({ occurrence, onClose }: { occurrence: Occurrence; onClose: () => void }) {
  const extraId = occurrence.extraLessonId;
  const [lessonId, setLessonId] = useState(occurrence.id);
  const [mode, setMode] = useState<'held' | 'missed' | null>(null);
  const [expected, setExpected] = useState<Snapshot | null>(null);
  const [side, setSide] = useState('');
  const [agreement, setAgreement] = useState('');
  const [comment, setComment] = useState('');
  const [day, setDay] = useState('');
  const [time, setTime] = useState('');
  const [error, setError] = useState('');
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const group = useGroupData(mode === 'held' && !extraId ? occurrence.group : null);
  const status = useQuery({
    queryKey: ['lesson-report', extraId ? 'extra' : 'course', extraId ?? lessonId],
    queryFn: () => api<ReportStatus>('GET', extraId ? `/api/extra-reports/${extraId}` : `/api/lesson-reports/${lessonId}`),
    refetchInterval: (query) => query.state.data?.blocker || query.state.data?.waiting ? 5000 : false,
  });
  const data = status.data;
  const blocker = data?.blocker;
  const blocked = status.isError || Boolean(blocker || data?.done || data?.waiting || !data?.available);

  function choose(lesson: Snapshot, next: 'held' | 'missed') {
    setError('');
    setExpected(lesson);
    setMode(next);
  }

  async function updatePlan() {
    const refreshed = await status.refetch();
    if (refreshed.isSuccess) {
      if (extraId) {
        setExpected(null);
        setMode(null);
      } else {
        setExpected(refreshed.data.lesson);
      }
    }
    void queryClient.invalidateQueries({ queryKey: ['calendar'] });
    void queryClient.invalidateQueries({ queryKey: ['teacherData'] });
    void queryClient.invalidateQueries({ queryKey: ['allData'] });
  }

  const send = useMutation({
    mutationFn: () => api('POST', extraId ? `/api/extra-reports/${extraId}` : `/api/lesson-reports/${lessonId}/missed`, {
      expected, side, agreement, comment,
      ...(agreement === 'yes' && (day || time) ? { proposed_date: day || null, proposed_time: time || null } : {}),
    }),
    onSuccess: () => {
      if (extraId) void queryClient.invalidateQueries({ queryKey: ['extra-lesson', extraId] });
      void queryClient.invalidateQueries({ queryKey: ['lesson-report'] });
      void queryClient.invalidateQueries({ queryKey: ['calendar'] });
      toast('Сигнал передан менеджеру.', 'ok');
      onClose();
    },
    onError: (err) => {
      setError(err instanceof ApiError ? extractErrorDetail(err.details) || err.message : 'Не удалось сохранить отчёт.');
      if (err instanceof ApiError && (err.status === 409 || (extraId && err.status === 404))) {
        void updatePlan();
      }
    },
  });

  if (mode === 'held' && extraId && expected && !blocked) {
    return <ExtraLessonRecordModal assignmentId={extraId} onClose={onClose}
      expectedDate={expected.date} expectedTime={expected.time} />;
  }
  if (mode === 'held' && expected && 'seq' in expected && group.data) {
    return <LessonForm
      group={occurrence.group} groupData={group.data} initialDate={expected.date}
      plannedLessonId={expected.id} plannedLessonNumber={expected.number} expected={expected}
      isSubstitution={!!occurrence.teacherOverride} onClose={onClose}
      reportBlocked={blocked || status.isFetching}
      onPlanConflict={() => { void updatePlan(); }}
    />;
  }

  const meeting = data?.lesson;
  const title = !meeting ? occurrence.group : 'kind' in meeting
    ? `${meeting.kind === 'makeup' ? 'Отработка' : 'Сверх курса'} · ${meeting.studentName}`
    : `${occurrence.group} · Урок №${meeting.seq}`;
  return (
    <Modal title={title} subtitle={data && `${data.lesson.date}, ${data.lesson.time} МСК`}
      onClose={onClose} busy={send.isPending}>
      {status.isLoading && <p>Загружаем данные занятия…</p>}
      {status.isError && <div className="lf-error" role="alert">Занятие изменилось или больше вам не назначено.</div>}
      {!status.isError && data?.waiting && <div className="lf-warn">Не состоялся · Ожидает решения менеджера.</div>}
      {!status.isError && data?.done && <p>Отчёт уже заполнен.</p>}
      {!status.isError && blocker && (
        <div className="lf-warn" role="status">
          <div>{blocker.kind === 'waiting' ? 'Ожидается решение менеджера по уроку' : 'Сначала заполните урок'} №{blocker.seq} от {blocker.date}, {blocker.time} МСК.</div>
          {blocker.teacherId !== data?.lesson.teacherId && blocker.teacherName &&
            <div>Назначен преподаватель {blocker.teacherName}.</div>}
          {blocker.id != null && blocker.teacherId === data?.lesson.teacherId &&
            <button type="button" className="btn-cancel" onClick={() => {
              setMode(null);
              setLessonId(blocker.id);
            }}>Открыть предыдущий урок</button>}
        </div>
      )}
      {data && !data.available && !data.done && !data.waiting && !blocker && <p>Занятие ещё не наступило.</p>}
      {!blocked && data && mode === null && <>
        {'kind' in data.lesson && <p>{data.lesson.groupName}</p>}
        <p>Урок состоялся?</p>
        <div className="lf-actions">
          <button type="button" className="btn-cancel" onClick={() => choose(data.lesson, 'held')}>Был</button>
          <button type="button" className="btn-cancel" onClick={() => choose(data.lesson, 'missed')}>Не был</button>
        </div>
      </>}
      {mode === 'held' && !extraId && !group.data && <p>{group.isError ? 'Не удалось загрузить список учеников.' : 'Загружаем список учеников…'}</p>}
      {mode === null && error && !blocked && <div role="alert">{error}</div>}
      {mode === 'missed' && !blocked && (
        <form className="lesson-report-fields"
          onSubmit={(event) => { event.preventDefault(); if (!blocked && !send.isPending) send.mutate(); }}>
          <Field label="С чьей стороны причина" required>
            <SelectInput aria-label="С чьей стороны причина" value={side} options={sideOptions}
              onChange={(event) => setSide(event.target.value)} />
          </Field>
          <Field label="Согласовали перенос?" required>
            <SelectInput aria-label="Согласовали перенос?" value={agreement} options={agreementOptions}
              onChange={(event) => setAgreement(event.target.value)} />
          </Field>
          <Field label="Почему урока не было" full required>
            <Textarea aria-label="Почему урока не было" value={comment}
              onChange={(event) => setComment(event.target.value)} maxLength={1000} rows={3} />
          </Field>
          {agreement === 'yes' && <>
            <Field label="Согласованная дата">
              <DateInput aria-label="Согласованная дата" value={day} onChange={(event) => setDay(event.target.value)} />
            </Field>
            <Field label="Согласованное время (МСК)">
              <TimeInput value={time} onChange={(event) => setTime(event.target.value)} />
            </Field>
          </>}
          {error && <div className="lf-error" role="alert">{error}</div>}
          <div className="lf-actions">
            <button type="button" className="btn-cancel" disabled={send.isPending} onClick={() => setMode(null)}>Назад</button>
            <button type="submit" className="btn-save" disabled={blocked || send.isPending || !side || !agreement || !comment.trim()}>
              {send.isPending ? 'Сохраняем…' : 'Сохранить и передать менеджеру'}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
