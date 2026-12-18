import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useEpisode, useSession, useShows } from '../../lib/queries';
import { api } from '../../lib/api';
import { dateTime, pending, phaseNames, statusOf } from '../../lib/format';
import { Chip, Cover, Dialog } from '../../components/Primitives';
import { ErrorNotice, Loading } from '../../components/Feedback';
import { useCommand } from './useCommand';
import { Pipeline } from './Pipeline';
import { Listen } from './Listen';
import { EditorialTab } from './EditorialTab';
import { HistoryTab } from './HistoryTab';
import { SourcesTab } from './SourcesTab';
import { ShortScript } from './ShortScript';
import { WritingBudget } from './WritingBudget';
const editorialStops: Record<string, string> = {
  episode_final_local_repair_exhausted:
    'The script still needs changes after the final review. The saved version is available to read.',
  episode_final_local_repair_requires_material:
    'The final review needs more source material to clear the script for recording.',
};

export function Episode() {
  const { id } = useParams(),
    data = useEpisode(id!),
    shows = useShows(),
    session = useSession(),
    [params, setParams] = useSearchParams();
  const [confirm, setConfirm] = useState(false);
  const client = useQueryClient();
  const command = useCommand(data.data!, () => setConfirm(false));
  const pause = useMutation({
    mutationFn: () => api.pause(id!),
    onSuccess: () => client.invalidateQueries({ queryKey: ['episode', id] }),
  });
  if (data.isPending)
    return (
      <div className="page">
        <Loading />
      </div>
    );
  if (data.error)
    return (
      <div className="page">
        <ErrorNotice error={data.error} retry={() => void data.refetch()} />
        <Link className="btn" to="/">
          Back home
        </Link>
      </div>
    );
  const e = data.data,
    show = shows.data?.find((s) => s.id === e.show_id),
    ready = ['assembled', 'accepted'].includes(e.status);
  const validTabs = [
    'progress',
    'plan',
    'script',
    'sources',
    'history',
    ...(ready ? ['listen'] : []),
  ];
  const tab = validTabs.includes(params.get('tab') || '')
    ? params.get('tab')!
    : ready
      ? 'listen'
      : 'progress';
  const operation = e.desired_state === 'paused' ? 'resume' : 'run';
  const editorialStop = e.status === 'needs_attention' && editorialStops[e.error_code || ''];
  const canRun = !editorialStop && !ready && !pending(e) && !e.active && session.data?.paid_actions;
  return (
    <div className="page">
      <div className="ep-head">
        <Cover name={e.topic} color={show?.color} />
        <div className="grow">
          <h1>{e.topic}</h1>
          <div className="meta">
            {show ? (
              <Link to={`/show/${show.id}`}>{show.name}</Link>
            ) : (
              <span>Existing episode</span>
            )}
            <span>·</span>
            <span>~{Math.round(Number(e.target_seconds) / 60)} min</span>
            <span>·</span>
            <span>{e.language}</span>
            <Chip value={statusOf(e)} />
          </div>
        </div>
      </div>
      <Pipeline episode={e} />
      <nav className="tabs episode-tabs" aria-label="Episode sections">
        {[
          [ready ? 'listen' : 'progress', ready ? 'Listen' : 'Progress'],
          ['plan', 'Plan'],
          ['script', 'Script'],
          ['sources', 'Sources'],
          ['history', 'History'],
        ].map(([value, label]) => (
          <button
            key={value}
            aria-current={tab === value ? 'page' : undefined}
            className={tab === value ? 'on' : ''}
            onClick={() => setParams({ tab: value })}
          >
            {label}
          </button>
        ))}
      </nav>
      {tab === 'progress' && (
        <div className="cols">
          <div className="stack">
            <section className="card hero">
              <Chip value={statusOf(e)} />
              <h2 className="hero-title">
                {e.command_status === 'queued'
                  ? 'Queued for production'
                  : e.status === 'prepared' && !e.active
                    ? 'Ready to generate'
                    : ready
                      ? 'Your recording is ready'
                      : e.active
                        ? phaseNames[e.phase] || 'In production'
                        : e.budget_stop
                          ? 'Writing budget reached'
                          : e.shortfall
                            ? 'Script shorter than requested'
                            : 'Production stopped'}
              </h2>
              <div className="kv">
                <span>Last updated</span>
                <time dateTime={e.updated_at}>{dateTime(e.updated_at)}</time>
              </div>
              {editorialStop && (
                <>
                  <p>{editorialStop}</p>
                  <button className="btn" onClick={() => setParams({ tab: 'script' })}>
                    Read saved script
                  </button>
                </>
              )}
              {e.budget_stop && (
                <WritingBudget
                  key={`${e.revision}:${e.budget_stop.stop_id}`}
                  episode={e}
                  stop={e.budget_stop}
                  canContinue={!!canRun}
                />
              )}
              {e.shortfall && !pending(e) && !e.active && (
                <ShortScript
                  key={`${e.run_id}:${e.revision}`}
                  episode={e}
                  shortfall={e.shortfall}
                  onRead={() => setParams({ tab: 'script' })}
                  canRecord={!!canRun}
                />
              )}
              {canRun && !e.budget_stop && !e.shortfall && (
                <button
                  className="btn grad lg"
                  disabled={command.isPending}
                  onClick={() =>
                    e.status === 'prepared'
                      ? command.mutate({
                          operation: 'run',
                          reason: 'Generate episode requested by the user.',
                        })
                      : setConfirm(true)
                  }
                >
                  {operation === 'resume'
                    ? 'Resume production'
                    : e.status === 'prepared'
                      ? 'Generate episode'
                      : 'Continue saved work'}
                </button>
              )}
              {!ready && e.active && e.desired_state !== 'paused' && e.status !== 'prepared' && (
                <button className="btn" disabled={pause.isPending} onClick={() => pause.mutate()}>
                  {pause.isPending ? 'Requesting pause…' : 'Pause production'}
                </button>
              )}
              {ready && (
                <button className="btn grad" onClick={() => setParams({ tab: 'listen' })}>
                  Listen to the episode
                </button>
              )}
            </section>
            <ErrorNotice error={pause.error} />
          </div>
          <aside className="stack">
            <section className="card pad">
              <h3>Your brief</h3>
              <p className="preserve">{e.topic}</p>
              <div className="kv">
                <span>Format</span>
                <span>{e.format === 'dialogue' ? 'Two hosts' : 'Solo'}</span>
              </div>
              <div className="kv">
                <span>Language</span>
                <span>{e.language}</span>
              </div>
              <div className="kv">
                <span>Target</span>
                <span>{Math.round(Number(e.target_seconds) / 60)} min</span>
              </div>
            </section>
          </aside>
        </div>
      )}
      {(tab === 'plan' || tab === 'script') && <EditorialTab episode={e} tab={tab} />}{' '}
      {tab === 'sources' && <SourcesTab episode={e} />}{' '}
      {tab === 'history' && <HistoryTab episode={e} />}{' '}
      {tab === 'listen' && (
        <Listen key={`${e.run_id}:${e.revision}`} episode={e} color={show?.color || 0} />
      )}
      {confirm && !e.shortfall && (
        <Dialog
          title={operation === 'resume' ? 'Resume production?' : 'Start production?'}
          onClose={() => {
            if (!command.isPending) setConfirm(false);
          }}
        >
          <p>Continue generating this episode? Additional charges may apply.</p>
          <ErrorNotice error={command.error} />
          <div className="foot">
            <button className="btn" disabled={command.isPending} onClick={() => setConfirm(false)}>
              Not yet
            </button>
            <button
              className="btn grad"
              disabled={command.isPending}
              onClick={() =>
                command.mutate({
                  operation,
                  reason: 'The user authorized production under the saved episode settings.',
                })
              }
            >
              {command.isPending ? 'Submitting…' : 'Confirm paid production'}
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
