import './lesson-journal.css';
import { HelpPopover } from '../../components/ui/HelpPopover';
import { useState } from 'react';
import { useParams, Navigate, useNavigate } from 'react-router-dom';
import { useLessonFull, useLessonMutations } from '../../hooks/useLessons';
import { useLessonDraft } from './useLessonDraft';
import { useApiError } from '../../hooks/useApiError';
import { useToast } from '../../components/ui/Toast';
import { useAuth } from '../../hooks/useAuth';
import { canWriteLessons, canSeeLessonPayroll, type Role } from '../../lib/permissions';
import { DetailShell, EntityCard, type DetailField } from '../../components/detail/DetailShell';
import { EntityLink } from '../../components/EntityLink';
import { PageLoading } from '../../components/ui/Skeleton';
import { fmtDate, fmtRub } from '../../lib/format';
import { Save, Check, MoreHorizontal, Wallet, Users, CalendarDays } from 'lucide-react';
import { NumberInput } from '../../components/form/NumberInput';

import { LESSON_TYPE_LABELS } from '../../lib/labels';
import type { LessonFull } from '../../lib/types';

export default function LessonDetailPage() {
  const [confirming, setConfirming] = useState(false);
  const params = useParams();
  const id = Number(params.id);
  const navigate = useNavigate();
  const { data, isLoading } = useLessonFull(id);
  const muts = useLessonMutations();
  const saving = muts.saveJournal.isPending;
  const draft = useLessonDraft(data, saving);
  const { lesson } = draft;
  const { toast } = useToast();
  const showError = useApiError();
  const { me } = useAuth();
  const role = me?.role as Role;
  const canWrite = canWriteLessons(role);
  const canSeePayroll = canSeeLessonPayroll(role);

  if (isLoading) return <PageLoading />;
  if (!lesson) return <Navigate to="/admin/lessons" replace />;

  const fields: DetailField<LessonFull>[] = [
    { key: 'id', label: 'ID' },
    { key: 'lesson_date', label: 'Дата', cell: (r) => fmtDate(r.lesson_date) },
    { key: 'lesson_number', label: 'Номер урока' },
    { key: 'lesson_type', label: 'Тип', cell: (r) => LESSON_TYPE_LABELS[r.lesson_type] || r.lesson_type },
    { key: 'group_name', label: 'Группа',
      cell: (r) => <EntityLink section="groups" id={r.group_id} text={r.group_name} /> },
    { key: 'teacher_name', label: 'Преподаватель',
      cell: (r) => <EntityLink section="teachers" id={r.teacher_id} text={r.teacher_name} /> },
    { key: 'original_teacher_name', label: 'Оригинальный препод',
      cell: (r) => <EntityLink section="teachers" id={r.original_teacher_id} text={r.original_teacher_name} /> },
    { key: 'lesson_duration_minutes', label: 'Длительность, мин' },
    { key: 'record_url', label: 'Запись', cell: (r) => r.record_url || '—' },
    { key: 'submitted_by_token', label: 'Токен' },
    { key: 'submitted_at', label: 'Создано', cell: (r) => fmtDate(r.submitted_at) },
  ];

  const handleDelete = async () => {
    try {
      await muts.remove.mutateAsync(lesson.id);
      toast('Урок удалён', 'ok');
      navigate('/admin/lessons');
    } catch (err) { showError(err); }
  };

  const save = async () => {
    if (!draft.dirty || saving || draft.invalid || draft.failed || draft.calculating) return;
    try {
      await muts.saveJournal.mutateAsync({ id, body: draft.body });
      draft.discard();
      toast('Урок сохранён', 'ok');
    } catch (err) {
      showError(err);
    }
  };

  const title = `Урок ${fmtDate(lesson.lesson_date)} · ${lesson.group_name || ''}`;
  const present = lesson.attendance.filter(a => a.present).length;
  const total = lesson.attendance.length;
  const rate = total ? present / total * 100 : 0;
  const mainFields = ['teacher_name', 'group_name', 'lesson_type', 'lesson_duration_minutes'];
  return (
    <DetailShell<LessonFull> title={title} row={lesson} fields={fields} hideCard
      backTo="/admin/lessons" parentLabel="Уроки"
      customHero={<header className="lj-title">
        <div>
          <h2>{title}</h2>
          <p>№ {lesson.lesson_number}　·　{lesson.lesson_type !== 'regular' && (LESSON_TYPE_LABELS[lesson.lesson_type] || lesson.lesson_type) + ' · '}{lesson.teacher_name}</p>
          {draft.dirty && <span className="lj-unsaved" role="status">
            {saving ? 'Сохраняем…' : 'Есть несохранённые изменения'}
          </span>}
        </div>
        {canWrite && (
          <div className="lj-controls">
            {draft.dirty && <button type="button" className="btn-secondary" disabled={saving}
              onClick={draft.discard}>Отменить изменения</button>}
            <button type="button" className="journal-save"
              disabled={!draft.dirty || saving || draft.invalid || draft.failed || draft.calculating}
              onClick={save}>
              <Save size={17} aria-hidden="true" /> Сохранить
            </button>
            <details className="lj-menu" onToggle={e => { if (!e.currentTarget.open) setConfirming(false); }}
              onKeyDown={e => { if (e.key === 'Escape') e.currentTarget.open = false; }}
              onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false; }}>
              <summary aria-label="Действия с уроком"><MoreHorizontal size={18} /></summary>
              <button type="button" className="delete-btn" disabled={muts.remove.isPending || draft.dirty || saving}
                onClick={() => confirming ? void handleDelete() : setConfirming(true)}>
                {confirming ? 'Подтвердить удаление' : 'Удалить урок'}
              </button>
            </details>
          </div>
        )}
      </header>}>
      <div className="lesson-journal">
        <div className="journal-side">
          <section className="journal-panel">
            <h3><CalendarDays />Данные урока</h3>
            <dl>
              {mainFields.map(key => {
                const field = fields.find(f => f.key === key)!;
                return <div key={key}><dt>{key === 'lesson_duration_minutes' ? 'Длительность' : field.label}</dt>
                  <dd>{key === 'lesson_duration_minutes' ? (lesson.lesson_duration_minutes ? lesson.lesson_duration_minutes + ' минут' : '—')
                    : field.cell ? field.cell(lesson) : lesson[key as keyof LessonFull]?.toString()}</dd></div>;
              })}
            </dl>
            <details><summary>Дополнительные данные</summary>
              <EntityCard row={lesson} collapsible={false} fields={fields.filter(f => !mainFields.includes(f.key))} />
            </details>
          </section>
          {canSeePayroll && (
            <div className="journal-panel">
              <h3><Wallet />Зарплата <span className="lj-tag">{lesson.payroll?.is_manual ? "Вручную" : "По ставке"}</span></h3>
              {!lesson.payroll ? (
                <div className="memberships__empty">Зарплата для этого урока не создана</div>
              ) : (
                <>
                  <div className="payroll-edit">
                    <div className="field">
                      <label htmlFor="payroll-payment">Оплата, ₽</label>
                      <NumberInput id="payroll-payment" step={0.01} min={0}
                        value={lesson.payroll.payment} disabled={saving}
                        onChange={e => draft.setAmount('payment', e.currentTarget.value)} />
                    </div>
                    <div className="field">
                      <label htmlFor="payroll-penalty">Штраф, ₽</label>
                      <NumberInput id="payroll-penalty" step={0.01} min={0}
                        value={lesson.payroll.penalty} disabled={saving}
                        onChange={e => draft.setAmount('penalty', e.currentTarget.value)} />
                    </div>
                  </div>
                  <div className="journal-total" aria-live="polite">
                    {draft.calculating ? 'Пересчитываем…' : draft.invalid ? 'Проверьте суммы' :
                      draft.failed ? <>Расчёт недоступен <button type="button" className="btn-secondary"
                        onClick={draft.retry}>Повторить</button></> :
                      <>{draft.dirty ? 'Предварительно' : 'К выплате'} <strong>{fmtRub(Number(lesson.payroll.payment) - Number(lesson.payroll.penalty))}</strong></>}
                  </div>
                  <div className="payroll-lesson-note">
                    {lesson.payroll.is_manual && (
                      <p className="payroll-lesson-note__manual">
                        {' '}расчёт системы: {fmtRub(lesson.payroll.calc_payment)}
                        {lesson.payroll.calc_penalty != null && Number(lesson.payroll.calc_penalty) > 0
                          ? `, штраф ${fmtRub(lesson.payroll.calc_penalty)}` : ''}
                        {' '}
                        <button type="button" className="btn-secondary" disabled={saving}
                          onClick={draft.resetPayroll}>Сбросить к расчёту</button>
                      </p>
                    )}
                    <p className="payroll-note-full">
                      Как посчитано: {lesson.payroll.rule_note || '—'}
                    </p>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
        <div className="journal-panel">
          <h3><Users />Посещаемость <span className="lj-count">{present} из {total}</span></h3>
          {total === 0 ? (
            <p>Нет записей посещаемости</p>
          ) : (
            <>
              <div className="lj-progress"><div style={{ width: rate + '%' }} /></div>
              <div className="journal-head"><div>Ученик</div><div>Присутствие</div></div>
              {lesson.attendance.map((a) => (
                <div key={a.student_id} className="journal-student">
                  <span className="lj-avatar">{a.student_name?.trim().charAt(0) || '#'}</span>
                  <div className="lj-name">
                    <EntityLink section="students" id={a.student_id} text={a.student_name || `#${a.student_id}`} />
                  </div>
                  <button type="button" className={a.present ? 'lj-present' : 'lj-absent'}
                    aria-pressed={a.present} aria-label={a.student_name + (a.present ? ': был' : ': отсутствовал')}
                    disabled={!canWrite || a.compensated || saving}
                    onClick={() => draft.toggle(a.student_id, !a.present)}>
                    {a.present ? <><Check size={15} /> Был</> : 'Отсутствовал'}
                  </button>
                  <div>
                    {a.compensated && (
                      <span className="status-badge status-badge--info"
                        >
                        Компенсирован <HelpPopover>Пропуск закрыт доп.уроком или сожжён — правка только через раздел «Доп.уроки»</HelpPopover>
                      </span>
                    )}
                  </div>

                </div>
              ))}
            </>
          )}
        </div>

      </div>
    </DetailShell>
  );
}
