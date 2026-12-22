import { useId, useRef, useState, type FormEvent } from 'react';
import { Field } from '../../components/form/Field';
import { TextInput } from '../../components/form/TextInput';
import { Textarea } from '../../components/form/Textarea';
import { Button } from '../../components/ui/Button';
import { Dialog } from '../../components/ui/Dialog';
import { ApiError, api, apiUploadWithProgress } from '../../lib/api';
import { METHODICS_API, type Course, type CourseDetail, type Lesson } from '../../components/methodics/catalog';

export type EditTarget =
  | { type: 'course'; item?: Course }
  | { type: 'lesson'; course: CourseDetail; item?: Lesson };

type Slot = 'presentation' | 'guide';
type Selection = File | number | null | undefined;

const FILE_LIMIT = 50 * 1024 * 1024;

function inputError(error: unknown, fallback: string) {
  if (error instanceof ApiError) {
    if (error.status === 413) return 'Размер файла превышает 50 МБ.';
    if (error.details && typeof error.details === 'object') {
      const field = Object.values(error.details).find(Array.isArray);
      if (field?.length) return String(field[0]);
    }
    return error.message || fallback;
  }
  return fallback;
}

export function EditMethodics({ target, onClose, onSaved }: {
  target: EditTarget;
  onClose: () => void;
  onSaved: (course?: Course) => Promise<void>;
}) {
  const formId = useId();
  const [title, setTitle] = useState(target.item?.title ?? '');
  const [description, setDescription] = useState(target.item?.description ?? '');
  const [files, setFiles] = useState<Partial<Record<Slot, Selection>>>({});
  const [fileLabels, setFileLabels] = useState<Partial<Record<Slot, string>>>({});
  const [fileErrors, setFileErrors] = useState<Partial<Record<Slot, string>>>({});
  const [upload, setUpload] = useState<{ slot: Slot; percent: number }>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const isLesson = target.type === 'lesson';
  const tooLarge = Object.values(files).some((file) => file instanceof File && file.size > FILE_LIMIT);

  function choose(slot: Slot, file: File | null) {
    const message = file && file.size > FILE_LIMIT ? 'Размер файла превышает 50 МБ.' : undefined;
    setFileErrors((prev) => ({ ...prev, [slot]: message }));
    setFiles((prev) => ({ ...prev, [slot]: file }));
    setFileLabels((prev) => ({ ...prev, [slot]: file?.name }));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting.current || tooLarge) return;
    submitting.current = true;
    setBusy(true);
    setError('');
    setFileErrors({});
    try {
      if (target.type === 'course') {
        const path = METHODICS_API + '/courses' + (target.item ? '/' + target.item.id : '');
        const course = await api<Course>(target.item ? 'PATCH' : 'POST', path, { title, description });
        await onSaved(course);
        return;
      }

      const fields: Partial<Record<'presentation_file_id' | 'guide_file_id', number | null>> = {};
      for (const slot of ['presentation', 'guide'] as const) {
        const selection = files[slot];
        if (selection instanceof File) {
          setUpload({ slot, percent: 0 });
          try {
            const result = await apiUploadWithProgress<{ id: number }>(
              METHODICS_API + '/files', selection, (percent) => setUpload({ slot, percent }),
            );
            fields[slot + '_file_id' as keyof typeof fields] = result.id;
            setFiles((prev) => ({ ...prev, [slot]: result.id }));
          } catch (failure) {
            setFileErrors((prev) => ({ ...prev, [slot]: inputError(failure, 'Не удалось загрузить файл.') }));
            return;
          } finally {
            setUpload(undefined);
          }
        } else if (selection !== undefined) {
          fields[slot + '_file_id' as keyof typeof fields] = selection;
        }
      }

      const path = METHODICS_API + '/lessons' + (target.item ? '/' + target.item.id : '');
      await api(target.item ? 'PATCH' : 'POST', path, {
        title, description, course_id: target.course.id, ...fields,
      });
      await onSaved();
    } catch (failure) {
      setError(inputError(failure, 'Не удалось сохранить изменения.'));
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !busy) onClose(); }}
      title={target.item ? (isLesson ? 'Изменить урок' : 'Изменить курс') : (isLesson ? 'Новый урок' : 'Новый курс')}
      footer={<>
        <Button onClick={onClose} disabled={busy}>Отмена</Button>
        <Button variant="primary" type="submit" form={formId} disabled={busy || tooLarge}>
          {busy ? 'Сохраняем…' : 'Сохранить'}
        </Button>
      </>}>
      <form id={formId} className="modal-form" onSubmit={(event) => { void submit(event); }}>
        <Field label="Название" required full>
          <TextInput value={title} aria-label="Название" required maxLength={200} disabled={busy}
            onChange={(event) => setTitle(event.target.value)} />
        </Field>
        <Field label="Описание" full>
          <Textarea value={description} aria-label="Описание" rows={3} disabled={busy}
            onChange={(event) => setDescription(event.target.value)} />
        </Field>
        {target.type === 'lesson' && (['presentation', 'guide'] as const).map((slot) => (
          <FileSlot key={slot} label={slot === 'presentation' ? 'Презентация' : 'Для преподавателя'}
            name={files[slot] === undefined ? target.item?.[slot + '_name' as 'presentation_name' | 'guide_name'] : fileLabels[slot]}
            error={fileErrors[slot]} busy={busy} percent={upload?.slot === slot ? upload.percent : undefined}
            onChoose={(file) => choose(slot, file)} />
        ))}
        {error && <div className="field field--full field-error" role="alert">{error}</div>}
      </form>
    </Dialog>
  );
}

function FileSlot({ label, name, error, busy, percent, onChoose }: {
  label: string;
  name?: string | null;
  error?: string;
  busy: boolean;
  percent?: number;
  onChoose: (file: File | null) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <Field label={label} full>
      <div className="methodics-upload" role="group" aria-label={label}>
        <p className="methodics-upload__name">{name || 'HTML или PDF до 50 МБ'}</p>
        <div className="methodics-upload__buttons">
          <Button size="sm" disabled={busy} onClick={() => input.current?.click()}>{name ? 'Заменить' : 'Выбрать файл'}</Button>
          {(name || error) && <Button size="sm" variant="ghost" disabled={busy} onClick={() => onChoose(null)}>Убрать</Button>}
        </div>
        <input ref={input} type="file" accept=".html,.htm,.pdf" hidden disabled={busy} aria-label={label}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) onChoose(file);
            event.target.value = '';
          }} />
        {percent !== undefined && <progress aria-label={'Загрузка: ' + label} max={100} value={percent} />}
        {error && <div className="field-error" role="alert">{error}</div>}
      </div>
    </Field>
  );
}
