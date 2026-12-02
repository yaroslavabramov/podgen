import type { Episode } from '../../../lib/types';

export function RepairProgress({ episode }: { episode: Episode }) {
  const queued = episode.command_status === 'queued';
  return (
    <section className="card task audio-review" role="status" aria-live="polite">
      <div className="done-card">
        <div className="ready-badge">{queued ? '◷' : '↻'}</div>
        <h2>{queued ? 'Re-recording queued' : 'Re-recording selected spots'}</h2>
        <p className="small muted">
          {queued ? 'Waiting to start.' : 'Preparing and checking the new takes.'}
        </p>
      </div>
    </section>
  );
}
