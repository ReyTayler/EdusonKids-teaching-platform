import { lazy, Suspense } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { api } from '../../lib/api';
import { PageLoading } from '../../components/ui/Skeleton';
import { PageHeader } from '../../components/shell/PageHeader';
import { RegistrySearch } from './registry/RegistrySearch';
import { MissedSearch } from './MissedSearch';
import { FillSearch } from './fill/FillSearch';

// Реестр — отдельный чанк: таблица/сигналы грузятся только при открытии вкладки.
const RegistryTab = lazy(() => import('./registry/RegistryTab'));
const FillTab = lazy(() => import('./fill/FillTab'));
const MissedLessonsTab = lazy(() => import('./MissedLessonsTab'));

type Tab = 'registry' | 'fill' | 'missed';

export default function DashboardPage() {
  const [sp, setSp] = useSearchParams();
  const selectedTab = sp.get('tab');
  const tab: Tab = selectedTab === 'fill' || selectedTab === 'missed' ? selectedTab : 'registry';
  const { data: counts } = useQuery({
    queryKey: ['lesson-report-counts'],
    queryFn: () => api<{ unfilled: number; missed: number }>('GET', '/api/admin/dashboard/lesson-report-counts'),
    refetchInterval: 20_000,
  });

  const setTab = (t: Tab) => {
    const next = new URLSearchParams(sp);
    next.delete('report');
    if (t === 'registry') next.delete('tab');
    else next.set('tab', t);
    setSp(next, { replace: true });
  };

  return (
    <div className="dashboard">
      <PageHeader
        title="Дашборд"
        // Лупа — в шапке для активной вкладки (по активной).
        actions={tab === 'registry' ? (
          <RegistrySearch />
        ) : tab === 'fill' ? <FillSearch /> : <MissedSearch />}
      />

      <nav className="tabs__list" role="tablist" aria-label="Разделы дашборда">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'registry'}
          className={`tabs__tab${tab === 'registry' ? ' is-active' : ''}`}
          onClick={() => setTab('registry')}
        >
          Реестр
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'fill'}
          className={`tabs__tab${tab === 'fill' ? ' is-active' : ''}`}
          onClick={() => setTab('fill')}
        >
          Заполнить {counts && <span className="dash-tab-count dash-tab-count--fill" data-empty={counts.unfilled === 0}>{counts.unfilled}</span>}
        </button>
        <button
          type="button" role="tab" aria-selected={tab === 'missed'}
          className={`tabs__tab${tab === 'missed' ? ' is-active' : ''}`}
          onClick={() => setTab('missed')}
        >
          Не состоялись {counts && <span className="dash-tab-count dash-tab-count--missed" data-empty={counts.missed === 0}>{counts.missed}</span>}
        </button>
      </nav>

      {tab === 'registry' && (
        <Suspense fallback={<PageLoading />}>
          <RegistryTab />
        </Suspense>
      )}
      {tab === 'fill' && (
        <Suspense fallback={<PageLoading />}>
          <FillTab />
        </Suspense>
      )}
      {tab === 'missed' && (
        <Suspense fallback={<PageLoading />}>
          <MissedLessonsTab />
        </Suspense>
      )}
    </div>
  );
}
