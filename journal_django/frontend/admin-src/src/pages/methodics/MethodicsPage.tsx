import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useNavigate, useParams } from 'react-router-dom';
import { CatalogContent, CatalogError } from '../../components/methodics/CatalogContent';
import {
  METHODICS_API, METHODICS_KEY, METHODICS_TITLE, useMethodicsCatalog, type Course, type Lesson,
} from '../../components/methodics/catalog';
import { PageHeader } from '../../components/shell/PageHeader';
import { Button } from '../../components/ui/Button';
import { ConfirmModal } from '../../components/ui/ConfirmModal';
import { PageLoading } from '../../components/ui/Skeleton';
import { useApiError } from '../../hooks/useApiError';
import { useAuth } from '../../hooks/useAuth';
import { ApiError, api } from '../../lib/api';
import { EditMethodics, type EditTarget } from './EditMethodics';
import { SortCatalog } from './SortCatalog';

const BASE = '/admin/methodics';

export default function MethodicsPage() {
  const { slug } = useParams();
  const navigate = useNavigate();
  const { me } = useAuth();
  const queryClient = useQueryClient();
  const showError = useApiError();
  const [edit, setEdit] = useState<EditTarget>();
  const [remove, setRemove] = useState<{ item: Course; kind: 'courses' | 'lessons' }>();
  const [deleting, setDeleting] = useState(false);
  const [sorting, setSorting] = useState(false);
  const { coursesQuery, courseQuery, active } = useMethodicsCatalog(slug);
  const course = courseQuery.data;
  const canEdit = me?.role === 'superadmin';
  const title = course?.title ?? METHODICS_TITLE;

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: METHODICS_KEY });
  }

  async function reorder(ids: number[]) {
    if (sorting) return;
    setSorting(true);
    try {
      const orderPath = METHODICS_API + (course ? '/lessons/reorder' : '/courses/reorder');
      await api('POST', orderPath, course ? { ids, course_id: course.id } : { ids });
    } catch (failure) {
      showError(failure, 'Не удалось изменить порядок.');
    } finally {
      await refresh();
      setSorting(false);
    }
  }

  async function onSaved(saved?: Course) {
    setEdit(undefined);
    if (course && saved && saved.slug !== course.slug) {
      navigate(BASE + '/' + saved.slug, { replace: true });
    }
    await refresh();
  }

  async function onDelete() {
    if (!remove || deleting) return;
    setDeleting(true);
    try {
      await api('DELETE', METHODICS_API + '/' + remove.kind + '/' + remove.item.id);
      setRemove(undefined);
      await refresh();
    } catch (failure) {
      showError(failure, 'Не удалось удалить.');
    } finally {
      setDeleting(false);
    }
  }

  return (
    <>
      <PageHeader title={title}
        crumbs={slug ? [{ label: 'Все курсы', to: BASE }, { label: title }] : undefined}
        actions={canEdit && (!slug || course) && <>
          {course && <Button onClick={() => setEdit({ type: 'course', item: course })}>Изменить курс</Button>}
          <Button variant="primary" onClick={() => setEdit(course ? { type: 'lesson', course } : { type: 'course' })}>
            {course ? '+ Урок' : '+ Курс'}
          </Button>
        </>} />

      {active.isPending ? <PageLoading /> : active.isError ? (
        <CatalogError
          missing={active.error instanceof ApiError && active.error.status === 404}
          retry={() => { void active.refetch(); }}
        />
      ) : (
        <CatalogContent base={BASE} course={course} courses={coursesQuery.data}
          courseList={canEdit ? (items, className, render) => (
            <SortCatalog items={items} className={className} render={render} disabled={sorting}
              onReorder={(ids) => { void reorder(ids); }} onEdit={(item) => setEdit({ type: 'course', item })}
              onDelete={(item) => setRemove({ kind: 'courses', item })} />
          ) : undefined}
          lessonList={canEdit && course ? (items, className, render) => (
            <SortCatalog<Lesson> items={items} className={className} render={render} disabled={sorting}
              onReorder={(ids) => { void reorder(ids); }} onEdit={(item) => setEdit({ type: 'lesson', course, item })}
              onDelete={(item) => setRemove({ kind: 'lessons', item })} />
          ) : undefined} />
      )}

      {edit && <EditMethodics target={edit} onClose={() => setEdit(undefined)} onSaved={onSaved} />}
      {remove && <ConfirmModal danger isPending={deleting} confirmLabel="Удалить"
        title={remove.kind === 'courses' ? 'Удалить курс?' : 'Удалить урок?'}
        message={'«' + remove.item.title + '» будет удалён.'}
        onClose={() => { if (!deleting) setRemove(undefined); }} onConfirm={() => { void onDelete(); }} />}
    </>
  );
}
