import { Chip } from '../../components/Primitives';
import { Empty } from '../../components/Feedback';
import { fmt } from '../../lib/format';

type RecordValue = Record<string, unknown>;
const record = (value: unknown): RecordValue =>
  value && typeof value === 'object' && !Array.isArray(value) ? (value as RecordValue) : {};
const text = (value: unknown) => (typeof value === 'string' ? value : '');
const records = (value: unknown) => (Array.isArray(value) ? value.map(record) : []);
function duration(value: unknown) {
  const range = record(value);
  return typeof range.min_seconds === 'number' && typeof range.max_seconds === 'number'
    ? `${fmt(range.min_seconds)}–${fmt(range.max_seconds)}`
    : null;
}
function Passage({ label, value }: { label: string; value: unknown }) {
  const content = text(value);
  return content ? (
    <div className="plan-passage">
      <span className="label">{label}</span>
      <p className="preserve">{content}</p>
    </div>
  ) : null;
}
export function PlanView({ candidate, review }: { candidate: RecordValue; review: RecordValue }) {
  const plan = record(candidate.plan ?? candidate),
    acts = records(plan.acts),
    opening = record(plan.opening),
    ending = record(plan.ending);
  const length = duration(record(plan.duration_strategy).estimated_seconds_range);
  if (!text(plan.main_question))
    return (
      <Empty title="This saved plan uses an older format">
        The plan remains in the archive. This interface does not yet display its format.
      </Empty>
    );
  return (
    <div className="cols">
      <div className="stack">
        <section className="card pad">
          <div className="row spread">
            <span className="label">Central question</span>
            <Chip value={['ok', 'Approved by the editor']} />
          </div>
          <div className="plan-q preserve">{text(plan.main_question)}</div>
          <Passage label="What the listener will understand" value={plan.listener_promise} />
          <Passage label="The answer" value={plan.working_answer} />
          <Passage label="Story route" value={plan.route_summary} />
          <div className="divider" />
          <Passage label="Opening" value={opening.approach} />
          <Passage label="Opening question" value={opening.question_to_open} />
          {acts.map((act, i) => (
            <article className="act-row" key={i}>
              <span className="num">{String(i + 1).padStart(2, '0')}</span>
              <div>
                <h3>{text(act.title)}</h3>
                <p className="preserve">{text(act.intended_change_in_understanding)}</p>
                <Passage label="Question" value={act.listener_question} />
                {Object.keys(record(act.transitions)).length > 0 && (
                  <details className="small muted">
                    <summary>Connections to neighbouring acts</summary>
                    <Passage
                      label="From the previous act"
                      value={record(act.transitions).from_previous}
                    />
                    <Passage
                      label="Into the next act"
                      value={record(act.transitions).toward_next}
                    />
                  </details>
                )}
              </div>
              <span className="small muted">{duration(act.estimated_seconds_range)}</span>
            </article>
          ))}
          <div className="divider" />
          <Passage label="Where it lands" value={ending.last_moment ?? ending.answer_to_deliver} />
          <Passage label="Why end here" value={ending.why_end_here} />
        </section>
      </div>
      <aside className="stack sticky">
        <section className="card pad">
          <h3>Plan at a glance</h3>
          <div className="kv">
            <span>Acts</span>
            <span>{acts.length}</span>
          </div>
          {length && (
            <div className="kv">
              <span>Planned length</span>
              <span>{length}</span>
            </div>
          )}
          <p className="small muted">
            The writer receives this exact plan. User approval checkpoints are not connected yet.
          </p>
        </section>
        <section className="card pad">
          <h3>Separate editorial review</h3>
          <Passage
            label="Decision"
            value={review.decision === 'accept' ? 'Accepted' : review.decision}
          />
          <Passage label="Why" value={review.decision_reason} />
          <Passage label="What the listener takes away" value={review.listener_answer} />
          {Array.isArray(review.strengths) && review.strengths.length > 0 && (
            <ul>
              {review.strengths.map((strength, i) => (
                <li key={i}>{text(strength)}</li>
              ))}
            </ul>
          )}
          {records(review.findings).map((finding, i) => (
            <div className="note" key={i}>
              <p>{text(finding.explanation)}</p>
              <p className="small muted">{text(finding.required_outcome)}</p>
            </div>
          ))}
          <Passage label="Length assessment" value={review.duration_note} />
        </section>
      </aside>
    </div>
  );
}
