import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../../lib/api';
import type { ShowCast, CastHost, Preset } from '../../../lib/types';
import { Field, Section } from '../../../components/Primitives';
import { ErrorNotice, Loading } from '../../../components/Feedback';
import { VoiceButton } from './VoicePicker';
import './casting.css';

export function CastEditor({
  value,
  onChange,
  preset,
  controls,
}: {
  value: ShowCast;
  onChange: (v: ShowCast) => void;
  preset: Preset;
  controls?: ReactNode;
}) {
  const suggestions = useQuery({
    queryKey: ['casting'],
    queryFn: api.casting,
    staleTime: Infinity,
  });
  const change = (id: string, patch: Partial<CastHost>) =>
    onChange({
      ...value,
      hosts: value.hosts.map((h) =>
        h.id === id
          ? { ...h, ...patch }
          : patch.role
            ? { ...h, role: patch.role === 'teller' ? 'listener' : 'teller' }
            : h,
      ),
    });
  if (suggestions.isPending) return <Loading />;
  if (suggestions.error)
    return <ErrorNotice error={suggestions.error} retry={() => void suggestions.refetch()} />;
  return (
    <Section
      title="Hosts"
      lead="Choose how your hosts sound and how they talk. Roles stay separate from personality."
    >
      {controls}
      <div className="cast-hosts">
        {value.hosts.map((host, i) => (
          <section className="host-edit cast-host" key={host.id} aria-label={`Host ${i + 1}`}>
            <span className="vface cast-avatar" aria-hidden="true">
              {Array.from(host.name)[0] || i + 1}
            </span>
            <div className="cast-host-fields">
              <h3>Host {i + 1}</h3>
              <div className="grid2">
                <Field label="Name on air">
                  <input
                    className="input"
                    aria-label={`Host ${i + 1} name`}
                    value={host.name}
                    maxLength={200}
                    required
                    onChange={(e) => change(host.id, { name: e.target.value })}
                  />
                </Field>
                <Field label="Voice">
                  <VoiceButton
                    preset={preset}
                    id={host.voice_id}
                    onChange={(voice_id) => change(host.id, { voice_id })}
                  />
                </Field>
              </div>
              <div className="grid2 cast-manner-row">
                {value.hosts.length === 2 && (
                  <Field label="Role">
                    <select
                      className="input"
                      aria-label={`Host ${i + 1} role`}
                      value={host.role}
                      onChange={(e) =>
                        change(host.id, { role: e.target.value as CastHost['role'] })
                      }
                    >
                      <option value="teller">Prepared the story</option>
                      <option value="listener">Hears it for the first time</option>
                    </select>
                  </Field>
                )}
                <Field label="How they talk">
                  <select
                    className="input"
                    aria-label={`Host ${i + 1} manner preset`}
                    value={host.manner_preset || ''}
                    onChange={(e) => {
                      const choice = suggestions.data.manners.find((p) => p.id === e.target.value);
                      change(
                        host.id,
                        choice
                          ? { manner: choice.description, manner_preset: choice.id }
                          : { manner_preset: null },
                      );
                    }}
                  >
                    <option value="">Custom</option>
                    {suggestions.data.manners.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </Field>
              </div>
              <textarea
                className="input"
                aria-label={`Host ${i + 1} manner`}
                value={host.manner}
                maxLength={10000}
                required
                onChange={(e) => change(host.id, { manner: e.target.value, manner_preset: null })}
              />
            </div>
          </section>
        ))}
      </div>
      {value.hosts.length === 2 && (
        <div className="relationship">
          <Field label="Their relationship">
            <select
              className="input"
              aria-label="Relationship preset"
              value={value.relationship_preset || ''}
              onChange={(e) => {
                const choice = suggestions.data.relationships.find((p) => p.id === e.target.value);
                onChange({
                  ...value,
                  relationship_preset: choice?.id || null,
                  relationship: choice?.description || value.relationship,
                });
              }}
            >
              <option value="">Custom</option>
              {suggestions.data.relationships.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
          <textarea
            className="input"
            aria-label="Relationship description"
            value={value.relationship}
            maxLength={10000}
            required
            onChange={(e) =>
              onChange({ ...value, relationship: e.target.value, relationship_preset: null })
            }
          />
        </div>
      )}
    </Section>
  );
}
