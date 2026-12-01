import type { Episode } from '../../lib/types';
const stages = ['Research', 'Sources', 'Writing & review', 'Audio', 'Your review', 'Accepted'];
export function Pipeline({ episode: e }: { episode: Episode }) {
  const active =
    e.status === 'accepted'
      ? 5
      : e.status === 'assembled'
        ? 4
        : e.phase === 'audio'
          ? 3
          : e.phase === 'materials'
            ? 1
            : ['writing', 'research_handoff', 'terminal_materials'].includes(e.phase)
              ? 2
              : 0;
  return (
    <div className="card pipeline" aria-label="Production stages">
      {stages.map((name, i) => {
        const done = e.status === 'accepted' || i < active;
        const current = i === active && !done;
        const waiting =
          ['assembled', 'prepared'].includes(e.status) || e.desired_state === 'paused';
        const state = done
          ? 'done'
          : current && e.status === 'assembled'
            ? 'plan-node'
            : current && !waiting
              ? 'cur'
              : '';
        return (
          <div key={name} className={`node ${state}`} aria-current={current ? 'step' : undefined}>
            <div className="bar" />
            <div className="nm">
              {done ? '✓ ' : ''}
              {name}
            </div>
          </div>
        );
      })}
    </div>
  );
}
