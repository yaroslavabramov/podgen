import { useInfiniteQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import type { Episode } from '../../lib/types';
import { ErrorNotice, Loading } from '../../components/Feedback';
import { dateTime } from '../../lib/format';
const events: Record<string, [string, string]> = {
  research: ['Podgen', 'Started researching the topic'],
  materials: ['Podgen', 'Started reading the sources'],
  writing: ['Podgen', 'Started planning and writing the story'],
  audio: ['Podgen', 'Script checked. Started recording'],
  recorded: ['Podgen', 'Recording ready to listen'],
  updated: ['Podgen', 'Updated the recording'],
  accepted: ['You', 'Accepted the recording'],
  paused: ['You', 'Paused production'],
  resumed: ['You', 'Resumed production'],
};
export function HistoryTab({ episode: e }: { episode: Episode }) {
  const data = useInfiniteQuery({
    queryKey: ['history', e.run_id, e.revision],
    queryFn: ({ pageParam }) => api.history(e.run_id, pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) => (page.length === 100 ? page.at(-1)?.revision : undefined),
  });
  if (data.isPending) return <Loading />;
  if (data.error) return <ErrorNotice error={data.error} retry={() => void data.refetch()} />;
  return (
    <div className="cols">
      <section className="card pad">
        <h2>History</h2>
        <ul className="hist">
          {data.data.pages.flat().map((h) => (
            <li
              key={h.revision}
              className={
                h.milestone === 'accepted'
                  ? 'you'
                  : ['recorded', 'updated'].includes(h.milestone)
                    ? 'ver'
                    : ''
              }
            >
              <time dateTime={h.created_at}>{dateTime(h.created_at)}</time>
              <span className="d">
                <i />
              </span>
              <div>
                <span className="who">{events[h.milestone]?.[0] || 'Podgen'}</span>
                {events[h.milestone]?.[1] || 'Production updated'}
              </div>
            </li>
          ))}
        </ul>
        {data.hasNextPage && (
          <button
            className="btn"
            disabled={data.isFetchingNextPage}
            onClick={() => void data.fetchNextPage()}
          >
            Earlier events
          </button>
        )}
        {!data.data.pages[0].length && <p className="muted">Production has not started yet.</p>}
      </section>
      <aside className="stack">
        <section className="card pad">
          <h3>Your episode’s journey</h3>
          <p className="small muted">
            Research, writing, recording and your decisions — all in one place.
          </p>
        </section>
      </aside>
    </div>
  );
}
