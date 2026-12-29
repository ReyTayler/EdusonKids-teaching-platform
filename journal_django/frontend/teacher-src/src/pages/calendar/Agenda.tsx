import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '@shared/lib/api';
import type { Occurrence } from '../../lib/types';

const day = new Intl.DateTimeFormat('ru-RU', {
  day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
});

type Props = {
  collapsed: boolean;
  onOpen: (lesson: Occurrence) => void;
  onReport: (lesson: Occurrence) => void;
};

export function Agenda({ collapsed, onOpen, onReport }: Props) {
  const [filter, setFilter] = useState('all');
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['calendar', 'agenda'],
    queryFn: () => api<{ occurrences: Occurrence[] }>('GET', '/api/calendar?agenda=1'),
    enabled: !collapsed,
    refetchInterval: 60000,
  });
  const rows = data?.occurrences ?? [];
  const upcoming = rows.filter(row => row.status === 'pending').slice(0, 4);
  const history = rows.filter(row => row.status === 'done' || row.status === 'overdue').reverse();
  const missing = history.filter(row => row.status === 'overdue').length;
  const filters = [
    { key: 'all', label: 'Все', count: history.length },
    { key: 'overdue', label: 'Надо заполнить', count: missing },
    { key: 'done', label: 'Заполнено', count: history.length - missing },
  ];

  function item(row: Occurrence) {
    const action = row.status === 'overdue' || row.reportWaiting ? onReport : onOpen;
    return (
      <button key={row.extraLessonId != null ? 'extra-' + row.extraLessonId : row.id}
        type="button" className="agenda-row" onClick={() => action(row)}>
        <span>{day.format(new Date(row.date))} · {row.time || 'Без времени'}</span>
        <strong>{row.groupDisplay}</strong>
        {row.status !== 'pending' && <small className={row.status}>
          {row.reportWaiting ? row.label : row.status === 'done' ? 'Заполнено' : 'Надо заполнить'}
        </small>}
      </button>
    );
  }

  return (
    <aside id="teacher-agenda" hidden={collapsed} className="agenda" aria-label="События и отчёты">
      {isError && <button type="button" onClick={() => refetch()}>Ошибка загрузки. Повторить</button>}
      {isLoading ? 'Загрузка занятий…' : data && <>
        <h2>Ближайшие события</h2>
        {upcoming.length ? upcoming.map(item) : <p>Нет предстоящих занятий</p>}
        <h2>Отчёты за всё время</h2>
        <div className="rf-chips">
          {filters.map(({ key, label, count }) => (
            <button type="button" key={key} aria-pressed={filter === key}
              className={'rf-chip ' + key + (filter === key ? ' active' : '')}
              onClick={() => setFilter(key)}>{label} · {count}</button>
          ))}
        </div>
        <div className="agenda-history" key={filter}>
          {history.filter(row => filter === 'all' || row.status === filter).map(item)}
        </div>
      </>}
    </aside>
  );
}
