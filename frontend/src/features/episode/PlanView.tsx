import { Chip } from '../../components/Primitives';
import { fmt } from '../../lib/format';
import type { StoryPlan } from '../../lib/types';

function duration(value: StoryPlan['duration']) {
  return value ? `${fmt(value.min_seconds)}–${fmt(value.max_seconds)}` : null;
}
export function PlanView({ plan }: { plan: StoryPlan }) {
  return (
    <div className="cols">
      <div className="stack">
        <section className="card pad">
          <div className="row spread">
            <span className="label">Central question</span>
            <Chip value={plan.checked ? ['ok', 'Checked by the editor'] : ['', 'Story plan']} />
          </div>
          <div className="plan-q preserve">{plan.question}</div>
          <div className="divider" />
          {plan.acts.map((act, i) => (
            <article className="act-row" key={i}>
              <span className="num">{String(i + 1).padStart(2, '0')}</span>
              <div>
                <b>{act.title}</b>
                <p className="preserve">{act.description}</p>
              </div>
              <span className="small muted">{duration(act.duration)}</span>
            </article>
          ))}
          {plan.ending && (
            <>
              <div className="divider" />
              <span className="label">Where it lands</span>
              <p className="preserve plan-ending">{plan.ending}</p>
            </>
          )}
        </section>
      </div>
      <aside className="stack sticky">
        <section className="card pad">
          <h3>Plan at a glance</h3>
          <div className="kv">
            <span>Acts</span>
            <span>{plan.acts.length}</span>
          </div>
          {plan.duration && (
            <div className="kv">
              <span>Planned length</span>
              <span>{duration(plan.duration)}</span>
            </div>
          )}
          <div className="kv">
            <span>Hosts</span>
            <span>{plan.hosts.join(' & ')}</span>
          </div>
        </section>
      </aside>
    </div>
  );
}
