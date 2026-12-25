import type { CancellationSide } from './types';

type State = 'open' | 'cancelled' | 'moved' | 'withdrawn' | 'burned';
export interface Report {
  meeting_id: number;
  created_at: string;
  expected_count?: number | null;
  id: number;
  group_id: number;
  group_name: string;
  teacher_name: string;
  seq: number | null;
  kind: 'course' | 'makeup' | 'extra';
  student_name: string | null;
  source_lesson_id: number | null;
  date: string;
  time: string;
  side: CancellationSide;
  comment: string;
  agreement: 'yes' | 'no' | 'discussing';
  proposed_date: string | null;
  proposed_time: string | null;
  state: State;
  needs_review: boolean;
  resolved_by: string | null;
  resolved_at: string | null;
  target_date: string | null;
  target_time: string | null;
  resolution_note: string;
}

export const endpoint = '/api/admin/dashboard/missed-lessons';
export const agreementLabels = { yes: 'Да', no: 'Нет', discussing: 'Обсуждают' };
export const stateLabels = { open: 'К решению', cancelled: 'Отменён', moved: 'Перенесён', withdrawn: 'Отозван', burned: 'Сожжён' };


export function meetingLabel(report: Report) {
  if (report.kind === 'makeup') return 'Отработка';
  if (report.kind === 'extra') return 'Сверх курса';
  return `Урок №${report.seq}`;
}
