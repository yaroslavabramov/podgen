import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import { dateTime, phaseNames } from '../../lib/format';
import type { Episode } from '../../lib/types';
import { Empty, ErrorNotice, Loading } from '../../components/Feedback';
import { PlanView } from './PlanView';
export function EditorialTab({ episode: e, tab }: { episode: Episode; tab: string }) {
  const data = useQuery({
    queryKey: ['editorial', e.run_id, e.revision],
    queryFn: () => api.editorial(e.run_id),
  });
  if (data.isPending) return <Loading />;
  if (data.error) return <ErrorNotice error={data.error} retry={() => void data.refetch()} />;
  if (tab === 'script')
    return data.data.script ? (
      <div className="card pad">
        {data.data.script.utterances.map((u, i) => (
          <div className="script-line" key={u.utterance_id || i}>
            <div className="speaker">{u.speaker}</div>
            <p>{u.text}</p>
          </div>
        ))}
      </div>
    ) : (
      <Empty title="No accepted script yet">
        The full script appears here when the independent readings accept it.
      </Empty>
    );
  return data.data.plan ? (
    <PlanView candidate={data.data.plan.candidate} review={data.data.plan.review} />
  ) : (
    <Empty title="The plan is not available yet">
      The proposed story and its separate review will appear here after planning clears.
    </Empty>
  );
}
export function SourcesTab({ episode: e }: { episode: Episode }) {
  const data = useQuery({
    queryKey: ['sources', e.run_id, e.revision],
    queryFn: () => api.sources(e.run_id),
  });
  if (data.isPending) return <Loading />;
  if (data.error) return <ErrorNotice error={data.error} retry={() => void data.refetch()} />;
  return (
    <section className="card pad">
      <h2>Research sources</h2>
      <p className="small muted">
        Links reported by research. A reported link does not establish that the document was read in
        full or cited on air.
      </p>
      {data.data.sources.length ? (
        data.data.sources.map((s, i) => (
          <article className="src" key={i}>
            <span className="num">{i + 1}</span>
            <div className="grow">
              <h3>
                {typeof s.title === 'string'
                  ? s.title
                  : typeof s.url === 'string'
                    ? s.url
                    : `Source ${i + 1}`}
              </h3>
              <p className="small muted">
                Linked in the retained research report. Exact local reading evidence is not
                displayed here yet.
              </p>
              {typeof s.url === 'string' && /^https?:\/\//i.test(s.url) && (
                <a className="btn sm" href={s.url} target="_blank" rel="noreferrer">
                  Open source
                </a>
              )}
            </div>
          </article>
        ))
      ) : (
        <Empty title="Research sources are not available yet" />
      )}
    </section>
  );
}
export function HistoryTab({ episode: e }: { episode: Episode }) {
  const data = useInfiniteQuery({
    queryKey: ['history', e.run_id, e.revision],
    queryFn: ({ pageParam }) => api.history(e.run_id, pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) => (page.length === 100 ? page.at(-1)?.revision : undefined),
  });
  if (data.isPending) return <Loading />;
  if (data.error) return <ErrorNotice error={data.error} />;
  return (
    <section className="card pad">
      <h2>Production history</h2>
      <ul className="hist">
        {data.data.pages.flat().map((h) => (
          <li key={h.revision}>
            <time dateTime={h.created_at}>{dateTime(h.created_at)}</time>
            <span className="d">
              <i />
            </span>
            <div>
              <span className="who">{phaseNames[h.payload.phase] || h.payload.phase}</span>
              {h.payload.status.replaceAll('_', ' ')}
              {h.payload.error_code && (
                <div className="small muted">{h.payload.error_code.replaceAll('_', ' ')}</div>
              )}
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
      {!data.data.pages[0].length && <p className="muted">Prepared. Production has not started.</p>}
    </section>
  );
}
