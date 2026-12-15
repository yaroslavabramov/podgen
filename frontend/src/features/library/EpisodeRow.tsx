import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Cover, Chip } from '../../components/Primitives';
import { ErrorNotice } from '../../components/Feedback';
import { api } from '../../lib/api';
import { dateTime, statusOf } from '../../lib/format';
import type { Episode, Show } from '../../lib/types';
export function EpisodeRow({ episode: e, show }: { episode: Episode; show?: Show }) {
  const client = useQueryClient();
  const archive = useMutation({
    mutationFn: () => api.archive(e.run_id, !e.archived),
    onSuccess: () => client.invalidateQueries({ queryKey: ['episodes'] }),
  });
  return (
    <>
      <div className="ep-row">
        <Link to={`/e/${e.run_id}`} aria-label={`Open ${e.topic}`}>
          <Cover name={e.topic} color={show?.color} />
        </Link>
        <Link className="ep-row-title" to={`/e/${e.run_id}`}>
          <div className="t">{e.topic}</div>
          <div className="q">
            {show?.name || 'Existing episode'} · {Math.round(Number(e.target_seconds) / 60)} min ·{' '}
            {e.language}
          </div>
        </Link>
        <Chip value={statusOf(e)} />
        <time className="when" dateTime={e.updated_at}>
          {dateTime(e.updated_at)}
        </time>
        {e.show_id && (
          <details className="row-menu">
            <summary className="kebab" aria-label={`Actions for ${e.topic}`}>
              ⋯
            </summary>
            <div className="menu">
              <Link
                to={`/new?show=${e.show_id}&topic=${encodeURIComponent(e.topic)}&minutes=${Math.round(Number(e.target_seconds) / 60)}`}
              >
                New episode from this brief
              </Link>
              <button disabled={archive.isPending} onClick={() => archive.mutate()}>
                {e.archived ? 'Restore from archive' : 'Archive'}
              </button>
            </div>
          </details>
        )}
      </div>
      <ErrorNotice error={archive.error} />
    </>
  );
}
