import { Link, useParams } from 'react-router-dom';
import { ApiError } from '@shared/lib/api';
import { CatalogContent, CatalogError } from '@shared/components/methodics/CatalogContent';
import { METHODICS_TITLE, useMethodicsCatalog } from '@shared/components/methodics/catalog';
import { PageHead } from '../../components/ui/PageHead';

export default function MethodicsPage() {
  const { slug } = useParams();
  const { coursesQuery, courseQuery, active } = useMethodicsCatalog(slug);
  const course = courseQuery.data;

  return (
    <>
      <PageHead title={course?.title ?? METHODICS_TITLE}
        lead={slug && <Link className="methodics-back" to="/methodics">← Все курсы</Link>} />
      {active.isPending ? <div className="cal-skel" aria-label="Загрузка" /> : active.isError ? (
        <CatalogError
          missing={active.error instanceof ApiError && active.error.status === 404}
          retry={() => { void active.refetch(); }}
        />
      ) : <CatalogContent base="/methodics" course={course} courses={coursesQuery.data} />}
    </>
  );
}
