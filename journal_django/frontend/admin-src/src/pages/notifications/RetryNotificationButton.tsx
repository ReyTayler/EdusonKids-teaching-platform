import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';

export function RetryNotificationButton({ id, onQueued }: { id: number; onQueued?: () => void }) {
  const queryClient = useQueryClient();
  const retry = useMutation({
    mutationFn: () => api('POST', '/api/admin/notifications/retry', { id }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['notifications'] });
      onQueued?.();
    },
  });
  return (
    <div onClick={(event) => event.stopPropagation()}>
      <button type="button" className="btn-cancel" disabled={retry.isPending || retry.isSuccess}
        onClick={() => retry.mutate()}>
        {retry.isPending ? 'Добавляем в очередь…' : 'Повторить'}
      </button>
      {retry.isError && <p role="alert">{retry.error.message}</p>}
    </div>
  );
}
