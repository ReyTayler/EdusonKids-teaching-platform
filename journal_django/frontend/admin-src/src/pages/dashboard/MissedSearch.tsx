import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { TableFilterPanel, type FilterField } from '../../components/filters';
import { api } from '../../lib/api';
import { endpoint, stateLabels } from '../../lib/missedLessons';
import { CANCELLATION_SIDE_LABELS } from '../../lib/labels';

type Choices = [number, string][];
const options = (items: Choices = []) => items.map(([id, label]) => ({ value: String(id), label }));
const keys = ['decision', 'side', 'teacher_id', 'group_id'];

export function missedFilters(params: URLSearchParams) {
  const filters: Record<string, string> = {};
  for (const key of keys) {
    const value = params.get('missed_' + key);
    if (value) filters[key] = value;
  }
  return filters;
}

export function MissedSearch() {
  const [params, setParams] = useSearchParams();
  const { data } = useQuery({
    queryKey: ['missed-lessons', 'options'],
    queryFn: () => api<{ teachers: Choices; groups: Choices }>('GET', endpoint + '?options=1'),
  });
  const fields: FilterField[] = [
    { kind: 'select', key: 'decision', label: 'Статус обработанного сигнала', allLabel: 'Все решения',
      options: Object.entries(stateLabels).filter(([key]) => key !== 'open').map(([value, label]) => ({ value, label })) },
    { kind: 'select', key: 'side', label: 'По чьей причине', allLabel: 'Все стороны',
      options: Object.entries(CANCELLATION_SIDE_LABELS).map(([value, label]) => ({ value, label })) },
    { kind: 'combobox', key: 'teacher_id', label: 'Преподаватель', allLabel: 'Все преподаватели',
      options: options(data?.teachers) },
    { kind: 'combobox', key: 'group_id', label: 'Группа', allLabel: 'Все группы',
      options: options(data?.groups) },
  ];
  return <TableFilterPanel label="Поиск сигналов" fields={fields} filters={missedFilters(params)}
    onApply={filters => {
      const next = new URLSearchParams(params);
      for (const key of keys) {
        if (filters[key]) next.set('missed_' + key, filters[key]);
        else next.delete('missed_' + key);
      }
      if (filters.decision) next.set('missed_queue', 'processed');
      setParams(next, { replace: true });
    }} />;
}
