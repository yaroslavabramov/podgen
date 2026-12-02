import type { ShowCast } from '../../lib/types';
import './storyteller.css';

export function StorytellerPicker({
  cast,
  selected,
  onChange,
}: {
  cast: ShowCast;
  selected: string;
  onChange: (id: string) => void;
}) {
  const usual = cast.hosts.find((h) => h.role === 'teller');
  return (
    <section className="card form-card">
      <div className="row spread">
        <h2>Who tells the story?</h2>
        <span className="small muted">Usually: {usual?.name}</span>
      </div>
      <p className="lead">
        The storyteller has done the reading. The other host hears it for the first time and reacts
        like a listener.
      </p>
      <div className="hosts storyteller-picker" role="radiogroup" aria-label="Storyteller">
        {cast.hosts.map((host, i) => (
          <button
            type="button"
            role="radio"
            aria-checked={selected === host.id}
            tabIndex={selected === host.id ? 0 : -1}
            onKeyDown={(event) => {
              if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return;
              event.preventDefault();
              const next = (i + 1) % cast.hosts.length;
              onChange(cast.hosts[next].id);
              event.currentTarget.parentElement
                ?.querySelectorAll<HTMLButtonElement>('[role="radio"]')
                [next]?.focus();
            }}
            aria-label={`${host.name} tells the story`}
            className={`host ${selected === host.id ? 'on' : ''}`}
            key={host.id}
            onClick={() => onChange(host.id)}
          >
            <span className="vface" style={{ background: i === 0 ? 'var(--a1)' : '#7856ff' }}>
              {host.name.slice(0, 1)}
            </span>
            <span className="grow">
              <b>{host.name}</b>
              <span className="host-manner" title={host.manner}>
                {host.manner}
              </span>
            </span>
            <span className={`chip ${selected === host.id ? 'accent' : ''}`}>
              {selected === host.id ? 'Tells the story' : 'Reacts'}
            </span>
          </button>
        ))}
      </div>
    </section>
  );
}
