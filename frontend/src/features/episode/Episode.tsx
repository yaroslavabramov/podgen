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
  const canRun =
    !ready &&
    !pending(e) &&
    !e.active &&
    e.worker_available !== false &&
    session.data?.paid_actions;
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
      {e.worker_available === false && (
        <div className="note error" role="alert">
          The background processor is unavailable. Your work is saved; restart the local server to
          continue.
        </div>
      )}
      {pending(e) && (
        <div className="note" role="status">
          {e.command_status === 'queued'
            ? 'Your operation is queued.'
            : 'Your operation is running.'}{' '}
          You can leave this page; the server keeps the work.
        </div>
      )}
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
                        : 'Production stopped'}
              </h2>
              <p>
                {e.command_status === 'queued'
                  ? 'Your episode is queued. Production will start automatically.'
                  : e.status === 'prepared' && !e.active
                    ? 'Your settings are saved. Generate the episode when you are ready.'
                    : e.desired_state === 'paused'
                      ? 'Production is paused. Your work is saved.'
                      : ready
                        ? 'Listen to your episode and review any flagged passages.'
                        : e.active
                          ? 'Podgen is working on your episode. You can leave this page and come back later.'
                          : 'Completed research and writing are saved. No production is running.'}
              </p>
              <div className="kv">
                <span>Last updated</span>
                <time dateTime={e.updated_at}>{dateTime(e.updated_at)}</time>
              </div>
              {canRun && (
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
      {confirm && (
        <Dialog
          title={operation === 'resume' ? 'Resume production?' : 'Start production?'}
          onClose={() => {
            if (!command.isPending) setConfirm(false);
          }}
        >
          <p>
            This authorizes paid research, writing, review and speech synthesis under this episode’s
            saved provider settings. Research cost can vary; a total estimate is not available yet.
          </p>
          <p className="small muted">
            The current interface does not provide a monthly spending limit.
          </p>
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
