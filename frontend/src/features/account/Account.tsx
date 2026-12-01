import { useSearchParams } from 'react-router-dom';
import { useSession } from '../../lib/queries';
import { Section } from '../../components/Primitives';
import { Unavailable } from '../../components/Feedback';
export function Account() {
  const { data } = useSession(),
    [params, setParams] = useSearchParams();
  const tab = params.get('tab') || 'profile';
  return (
    <div className="page narrow">
      <h1>Account</h1>
      <p className="muted">Your local Podgen workspace.</p>
      <nav className="tabs" aria-label="Account sections">
        {[
          ['profile', 'Profile'],
          ['billing', 'Usage & billing'],
          ['data', 'Data & privacy'],
          ['capabilities', 'Availability'],
        ].map(([value, label]) => (
          <button
            key={value}
            className={tab === value ? 'on' : ''}
            aria-current={tab === value ? 'page' : undefined}
            onClick={() => setParams({ tab: value })}
          >
            {label}
          </button>
        ))}
      </nav>
      {tab === 'profile' && (
        <>
          <Section
            title="Local operator"
            lead="This installation uses an existing project and operator identity."
          >
            <p>Your shows and episodes belong to this local workspace.</p>
            <details className="small muted">
              <summary>Installation details</summary>
              <div className="field">
                <span className="label">Project</span>
                <div className="mono wrap">{data?.project_id}</div>
              </div>
              <div className="field">
                <span className="label">Operator</span>
                <div className="mono wrap">{data?.actor_id}</div>
              </div>
            </details>
          </Section>
          <Section title="Notifications">
            <Unavailable>
              Email notifications, profile editing, team access and account sign-in are not
              available. This server is intended for use on this machine.
            </Unavailable>
          </Section>
        </>
      )}
      {tab === 'billing' && (
        <>
          <Section title="Production access">
            <div className="kv">
              <span>Paid actions</span>
              <span>{data?.paid_actions ? 'Enabled by the operator' : 'Disabled'}</span>
            </div>
            <p className="small muted">
              Research, writing and audio charges are retained by the production runtime. A complete
              invoice total is not exposed here.
            </p>
          </Section>
          <Section title="Usage & billing">
            <Unavailable>
              Payments, balance top-ups, subscriptions, monthly limits and consolidated cost reports
              are not implemented. No estimated totals are shown as actual charges.
            </Unavailable>
          </Section>
        </>
      )}
      {tab === 'data' && (
        <>
          <Section title="Your data">
            <p>
              Your shows, research and recordings are saved by the local server. The browser only
              retains an unsent episode brief.
            </p>
            <p className="small muted">
              Archiving an episode hides it from the active library. Its production records are
              retained.
            </p>
          </Section>
          <Section title="Data controls">
            <Unavailable>
              Account-wide export, retention settings and deletion workflows are not available.
              Accepted episodes provide their current WAV, full script and acceptance record.
            </Unavailable>
          </Section>
        </>
      )}
      {tab === 'capabilities' && (
        <>
          <Section title="Available now">
            <p>
              Versioned shows, episode preparation, production controls, real progress and history,
              plan and script inspection, source catalog, audio playback, confirmed finding repair,
              acceptance and downloads.
            </p>
          </Section>
          <Section title="Not connected yet">
            {data?.deferred.map((d) => (
              <div className="capability" key={d.name}>
                <h3>{d.name}</h3>
                <p className="small muted">{d.reason}</p>
              </div>
            ))}
          </Section>
        </>
      )}
    </div>
  );
}
