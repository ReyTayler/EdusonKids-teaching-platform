import { useEffect, useState } from 'react';
import { useBlocker } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import type { LessonFull } from '../../lib/types';

type Amount = 'payment' | 'penalty';
type Calculation = { payment: string; penalty: string; rule_note: string };
interface Draft {
  original: LessonFull;
  marks: Record<number, boolean>;
  amounts: Partial<Record<Amount, string>>;
  reset: boolean;
}

function useLeaveWarning(dirty: boolean) {
  const blocker = useBlocker(dirty);
  useEffect(() => {
    if (blocker.state !== 'blocked') return;
    if (window.confirm('В уроке есть несохранённые изменения. Выйти и потерять их?')) {
      blocker.proceed();
    } else {
      blocker.reset();
    }
  }, [blocker]);
  useEffect(() => {
    if (!dirty) return;
    function warn(event: BeforeUnloadEvent) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
}

export function useLessonDraft(data: LessonFull | undefined, saving: boolean) {
  const [draft, setDraft] = useState<Draft | null>(null);
  if (draft && data && draft.original.id !== data.id) setDraft(null);
  useEffect(() => {
    // Back/forward cache can restore a whole page without remounting React.
    function restore(event: PageTransitionEvent) {
      if (event.persisted) setDraft(null);
    }
    window.addEventListener('pageshow', restore);
    return () => window.removeEventListener('pageshow', restore);
  }, []);
  // Keep the original snapshot while editing, even if the query refetches on focus.
  const base = draft?.original ?? data;
  const payroll = base?.payroll;
  const marks = draft?.marks ?? {};
  const attendance = (base?.attendance ?? []).map(a => ({
    ...a, present: marks[a.student_id] ?? a.present,
  }));
  const changed = Object.entries(marks).map(([sid, present]) => ({ student_id: Number(sid), present }));
  const count = attendance.filter(a => a.present && !a.unpaid_skip).length;
  const reset = draft?.reset ?? false;
  const preview = useQuery({
    queryKey: ['lessons', base?.id, 'preview', base?.journal_version, count],
    queryFn: () => api<Calculation>('GET', `/api/admin/lessons/${base!.id}/journal?present=${count}`),
    enabled: !!payroll && (changed.length > 0 || reset),
    retry: false,
    gcTime: 0,
  });
  const manual = payroll?.is_manual && !reset;
  const calculated = changed.length || reset ? preview.data : undefined;
  const payment = String(draft?.amounts.payment ?? (!manual && calculated ? calculated.payment : payroll?.payment ?? 0));
  const penalty = String(draft?.amounts.penalty ?? (!manual && calculated ? calculated.penalty : payroll?.penalty ?? 0));
  const invalid = [payment, penalty].some(v => v === '' || !Number.isFinite(Number(v)) || Number(v) < 0);
  const dirty = !!draft && (changed.length > 0 || reset || Object.keys(draft.amounts).length > 0);
  useLeaveWarning(dirty);

  function edit(change: (current: Draft) => Draft) {
    if (!base || saving) return;
    setDraft(current => {
      const next = change(current ?? { original: base, marks: {}, amounts: {}, reset: false });
      if (!next.reset && !Object.keys(next.marks).length && !Object.keys(next.amounts).length) return null;
      return next;
    });
  }

  function toggle(sid: number, present: boolean) {
    edit(current => {
      const next = { ...current.marks };
      if (current.original.attendance.find(a => a.student_id === sid)?.present === present) delete next[sid];
      else next[sid] = present;
      return { ...current, marks: next };
    });
  }

  function setAmount(field: Amount, value: string) {
    edit(current => {
      const amounts = { ...current.amounts };
      const initial = !manual && calculated ? calculated[field] : payroll?.[field];
      if (value !== '' && Number(value) === Number(initial)) delete amounts[field];
      else amounts[field] = value;
      return { ...current, amounts };
    });
  }

  const lesson = base && {
    ...base, attendance,
    payroll: payroll && {
      ...payroll, payment, penalty,
      is_manual: !!manual || !!Object.keys(draft?.amounts ?? {}).length,
      calc_payment: calculated?.payment ?? payroll.calc_payment,
      calc_penalty: calculated?.penalty ?? payroll.calc_penalty,
      rule_note: calculated?.rule_note ?? payroll.rule_note,
    },
  };
  return {
    lesson, dirty, invalid, toggle, setAmount,
    calculating: preview.isFetching, failed: preview.isError, retry: () => void preview.refetch(),
    resetPayroll: () => edit(current => ({ ...current, reset: !!payroll?.is_manual, amounts: {} })),
    discard: () => setDraft(null),
    body: {
      version: base?.journal_version, attendance: changed,
      ...(reset && { reset: true }),
      ...(draft && Object.keys(draft.amounts).length > 0 && { payroll: draft.amounts }),
    },
  };
}
