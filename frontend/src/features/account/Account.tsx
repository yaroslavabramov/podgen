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
          <Section title="Workspace">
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
            <Unavailable>Notifications aren't available yet.</Unavailable>
          </Section>
        </>
      )}
      {tab === 'billing' && (
        <>
          <Section title="Production access">
            <div className="kv">
              <span>Generation</span>
              <span>{data?.paid_actions ? 'Enabled' : 'Disabled'}</span>
            </div>
          </Section>
          <Section title="Usage & billing">
            <Unavailable>Billing history and spending limits aren't available yet.</Unavailable>
          </Section>
        </>
      )}
      {tab === 'data' && (
        <>
          <Section title="Your data">
            <p>
              Shows, research and recordings are stored locally. Unfinished show setup and unsent
              episode questions are saved in this browser.
            </p>
            <p className="small muted">Archived episodes remain available under Archived.</p>
          </Section>
          <Section title="Data controls">
            <Unavailable>Account export and deletion aren't available yet.</Unavailable>
          </Section>
        </>
      )}
      {tab === 'capabilities' && (
        <>
          <Section title="Available now">
            <p>
              Shows, host settings, voice previews, episode generation, scripts, sources, audio
              playback, corrections and downloads.
            </p>
          </Section>
          <Section title="Not connected yet">
            {data?.deferred.map((d) => (
              <div className="capability" key={d.name}>
                <h3>{d.name}</h3>
              </div>
            ))}
          </Section>
        </>
      )}
    </div>
  );
}
