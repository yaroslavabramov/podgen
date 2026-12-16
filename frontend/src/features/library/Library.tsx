import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useEpisodes, useLiveEpisodes, useSession, useShows } from '../../lib/queries';
import { Cover } from '../../components/Primitives';
import { Empty, ErrorNotice, Loading } from '../../components/Feedback';
import { EpisodeRow } from './EpisodeRow';
import { draftKey, useShowDraft } from '../shows/showDraft';
const filters = ['All', 'Needs you', 'In progress', 'Accepted', 'Stopped', 'Archived'];
export function Library() {
  const { id } = useParams();
  const [filter, setFilter] = useState('All'),
    [search, setSearch] = useState(''),
    [query, setQuery] = useState('');
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search), 250);
    return () => clearTimeout(timer);
  }, [search]);
  useEffect(() => {
    setFilter('All');
    setSearch('');
    setQuery('');
  }, [id]);
  const categories: Record<string, string> = {
    All: 'all',
    'Needs you': 'needs',
    'In progress': 'live',
    Accepted: 'accepted',
    Stopped: 'stopped',
    Archived: 'archived',
  };
  const shows = useShows(),
    episodes = useEpisodes(id, categories[filter], query),
    needsQuery = useEpisodes(id, 'needs'),
    activeQuery = useLiveEpisodes(id),
    session = useSession();
  const draft = useShowDraft(draftKey(session.data));
  const all = episodes.data?.pages.flatMap((p) => p.items) || [],
    show = shows.data?.find((s) => s.id === id),
    preset = session.data?.presets.find((p) => p.id === show?.preset_id);
  if (shows.isPending || episodes.isPending)
    return (
      <div className="page">
        <Loading />
      </div>
    );
  if (shows.error || episodes.error)
    return (
      <div className="page">
        <ErrorNotice
          error={shows.error || episodes.error}
          retry={() => {
            void shows.refetch();
            void episodes.refetch();
          }}
        />
      </div>
    );
  if (id && !show)
    return (
      <div className="page">
        <Empty title="Show unavailable">
          <Link className="btn" to="/">
            Back home
          </Link>
        </Empty>
      </div>
    );
  const live = new Map(
    activeQuery.data?.pages.flatMap((p) => p.items.map((e) => [e.run_id, e] as const)),
  );
  const list = id
    ? all.map((e) => live.get(e.run_id) ?? e)
    : all.filter((e) => !e.needs_attention && !e.active && !live.has(e.run_id));
  const needs =
    needsQuery.data?.pages.flatMap((p) => p.items).filter((e) => !live.has(e.run_id)) || [];
  const greeting =
    new Date().getHours() < 12
      ? 'Good morning'
      : new Date().getHours() < 18
        ? 'Good afternoon'
        : 'Good evening';
  return (
    <div className="page">
      {!id && draft && (
        <div className="note row spread">
          <span>Show draft: {draft.value.name || 'Untitled show'}</span>
          <Link className="btn sm" to="/new-show">
            Continue setup
          </Link>
        </div>
      )}
      {show ? (
        <div className="show-hero">
          <Cover name={show.name} color={show.color} />
          <div className="grow">
            <h1>{show.name}</h1>
            <div className="muted hero-description">{show.description}</div>
            <div className="meta">
              {preset?.format === 'dialogue' ? 'Two hosts' : 'Solo'} ·{' '}
              {(show?.cast?.hosts || preset?.hosts)?.map((h) => h.name).join(' & ') ||
                'Profile unavailable'}{' '}
              · ~{show.minutes} min · {preset?.language}
            </div>
          </div>
          <div className="row">
            <Link className="btn" to={`/show/${id}/settings`}>
              Show settings
            </Link>
            <Link className="btn grad" to={`/new?show=${id}`}>
              New episode
            </Link>
          </div>
        </div>
      ) : (
        <div className="page-head">
          <div>
            <h1>{greeting}</h1>
            <div className="muted hero-description">Here’s what’s happening with your shows.</div>
          </div>
        </div>
      )}
      {needs.length > 0 && (
        <section className="card pad needs">
          <div className="row spread">
            <h2>Needs you</h2>
            <span className="small muted">
              {needs.length}
              {needsQuery.hasNextPage ? '+' : ''} {needs.length === 1 ? 'episode' : 'episodes'}
            </span>
          </div>
          {needs.map((e) => (
            <div className="need-row" key={e.run_id}>
              <Cover name={e.topic} color={shows.data?.find((s) => s.id === e.show_id)?.color} />
              <div className="grow">
                <b>{e.topic}</b>
                <div className="small muted">
                  {e.status === 'assembled' ? 'Ready to review.' : 'Production stopped.'}
                </div>
              </div>
              <Link
                className={`btn sm ${e.status === 'assembled' ? 'grad' : 'white'}`}
                to={`/e/${e.run_id}`}
              >
                {e.status === 'assembled' ? 'Listen' : 'Open'}
              </Link>
            </div>
          ))}
          {needsQuery.hasNextPage && (
            <button
              className="btn sm"
              disabled={needsQuery.isFetchingNextPage}
              onClick={() => void needsQuery.fetchNextPage()}
            >
              More episodes needing attention
            </button>
          )}
        </section>
      )}
      {!id && activeQuery.data?.pages.some((p) => p.items.length) && (
        <>
          <div className="label section-label">In progress</div>
          <div className="card">
            {activeQuery.data.pages
              .flatMap((p) => p.items)
              .map((e) => (
                <EpisodeRow
                  key={e.run_id}
                  episode={e}
                  show={shows.data?.find((s) => s.id === e.show_id)}
                />
              ))}
          </div>
          {activeQuery.hasNextPage && (
            <button className="btn sm" onClick={() => void activeQuery.fetchNextPage()}>
              More in progress
            </button>
          )}
        </>
      )}
      {!id && (
        <>
          <div className="row spread section-label">
            <span className="label">Your shows</span>
            <Link className="btn sm mobile-only" to="/new-show">
              New show
            </Link>
          </div>
          {shows.data?.length ? (
            <div className="home-grid">
              {shows.data.map((s) => (
                <Link className="card show-card" key={s.id} to={`/show/${s.id}`}>
                  <Cover name={s.name} color={s.color} />
                  <div>
                    <h3>{s.name}</h3>
                    <div className="small muted">~{s.minutes} min</div>
                    <div className="small muted">{s.description}</div>
                  </div>
                </Link>
              ))}
            </div>
          ) : (
            <Empty title="Your first show starts here">
              <p>Set up the audience, hosts and usual length.</p>
              <Link className="btn grad" to="/new-show">
                Create a show
              </Link>
            </Empty>
          )}
        </>
      )}
      {id ? (
        <div className="filters">
          <div className="ftabs" aria-label="Filter episodes">
            {filters.map((f) => (
              <button
                key={f}
                className={filter === f ? 'on' : ''}
                aria-pressed={filter === f}
                onClick={() => setFilter(f)}
              >
                {f}
              </button>
            ))}
          </div>
          <div className="search">
            <input
              aria-label="Search episodes"
              placeholder="Search episodes"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </div>
      ) : (
        <div className="label section-label">Recent</div>
      )}
      {list.length ? (
        <div className="card">
          {list.map((e) => (
            <EpisodeRow
              key={e.run_id}
              episode={e}
              show={shows.data?.find((s) => s.id === e.show_id)}
            />
          ))}
        </div>
      ) : (
        <Empty title={search ? 'No matching episodes' : 'No episodes here yet'}>
          {!search && (
            <Link className="btn" to={id ? `/new?show=${id}` : '/new'}>
              New episode
            </Link>
          )}
        </Empty>
      )}
      {episodes.hasNextPage && (
        <div className="load-more">
          <button
            className="btn"
            disabled={episodes.isFetchingNextPage}
            onClick={() => void episodes.fetchNextPage()}
          >
            Load more episodes
          </button>
        </div>
      )}
    </div>
  );
}
