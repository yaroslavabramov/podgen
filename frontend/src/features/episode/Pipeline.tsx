import type { Episode } from '../../lib/types';
const stages = [
  'Research',
  'Plan',
  'Script',
  'Fact-check',
  'Recording',
  'Listening check',
  'Listen & fix',
  'Accept',
];
export function Pipeline({ episode: e }: { episode: Episode }) {
  const budgetStage = e.budget_stop?.stage;
  const writingStage = budgetStage?.startsWith('plan')
    ? 1
    : budgetStage?.startsWith('reader-review') || budgetStage?.startsWith('fact-review')
      ? 3
      : 2;
  const active =
    e.status === 'accepted'
      ? 8
      : e.status === 'assembled'
        ? 6
        : e.phase === 'audio'
          ? 4
          : ['writing', 'research_handoff', 'terminal_materials'].includes(e.phase)
            ? writingStage
            : 0;
  return (
    <div className="card pipe" aria-label="Production stages">
      <div className="grp" style={{ gridColumn: '1/7' }}>
        Podgen
      </div>
      <div className="sep" />
      <div className="grp" style={{ gridColumn: '8/10' }}>
        You
      </div>
      {stages.map((name, i) => {
        const done = i < active && (i !== 5 || e.verified_audio);
        const current = i === active;
        const state = done
          ? 'done'
          : !current
            ? ''
            : e.status === 'assembled'
              ? 'plan-node'
              : e.active
                ? 'cur'
                : 'stopped-node';
        return (
          <div key={name} className={`node ${state}`} aria-current={current ? 'step' : undefined}>
            <div className="bar" />
            <div className="nm">
              {done && <span className="ck">✓</span>}
              {name}
            </div>
          </div>
        );
      })}
    </div>
  );
}
