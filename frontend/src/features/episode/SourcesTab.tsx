import { useQuery } from '@tanstack/react-query';
import { api } from '../../lib/api';
import type { Episode } from '../../lib/types';
import { Empty, ErrorNotice, Loading } from '../../components/Feedback';
export function SourcesTab({ episode: e }: { episode: Episode }) {
  const data = useQuery({
    queryKey: ['sources', e.run_id, e.revision],
    queryFn: () => api.sources(e.run_id),
  });
  if (data.isPending) return <Loading />;
  if (data.error) return <ErrorNotice error={data.error} retry={() => void data.refetch()} />;
  const sources = data.data.sources;
  const saved = sources.filter((s) => s.status === 'available').length;
  const partial = sources.filter((s) => s.status === 'partial').length;
  return (
    <div className="cols">
      <div className="stack">
        <div className="src-stat">
          <div>
            <b>{sources.length}</b>
            <span>sources found</span>
          </div>
          <div>
            <b>{saved}</b>
            <span>saved sources</span>
          </div>
          <div>
            <b>{partial}</b>
            <span>partly available</span>
          </div>
        </div>
        <section className="card pad">
          <div className="row spread">
            <h2>Sources</h2>
            <span className="small muted">{data.data.sources.length} sources</span>
          </div>
          {data.data.sources.length ? (
            data.data.sources.map((s, i) => (
              <article className="src" key={i}>
                <span className="num">{i + 1}</span>
                <div className="grow">
                  <div className="row spread">
                    <h3>{String(s.title)}</h3>
                    <span className="source-state">
                      {s.status === 'available'
                        ? 'Saved'
                        : s.status === 'partial'
                          ? 'Partly available'
                          : s.status === 'unavailable'
                            ? 'Unavailable'
                            : 'Research link'}
                    </span>
                  </div>
                  <p className="small muted">{String(s.domain || '')}</p>
                  {typeof s.url === 'string' && /^https?:\/\//i.test(s.url) && (
                    <a className="btn sm" href={s.url} target="_blank" rel="noreferrer">
                      Open source ↗
                    </a>
                  )}
                </div>
              </article>
            ))
          ) : (
            <Empty title="No sources saved yet" />
          )}
        </section>
      </div>
      <aside className="stack sticky">
        <section className="card pad">
          <h3>Research library</h3>
          <p className="small muted">
            The sources collected for this episode. Open an article to explore it further.
          </p>
        </section>
      </aside>
    </div>
  );
}
