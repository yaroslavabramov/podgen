import type { ReactNode } from 'react';
import type { Preset, ShowInput, ShowCast, Voice } from '../../lib/types';
import { Field } from '../../components/Primitives';

// A saved show without a cast uses its provisioned hosts, not today's defaults.
export function showCast(show?: ShowInput, preset?: Preset): ShowCast | undefined {
  if (show?.cast) return show.cast;
  const defaults = preset?.default_cast;
  if (!defaults || !preset || !show || show.preset_hash !== preset.hash) return undefined;
  return {
    ...defaults,
    hosts: defaults.hosts.map((host, i) => {
      const original = preset.hosts[i];
      return {
        ...host,
        voice_id: original?.voice_id ?? host.voice_id,
        ...(original?.character && { manner: original.character, manner_preset: null }),
      };
    }),
  };
}

export function LanguagePicker({
  presets,
  selected,
  onChange,
}: {
  presets: Preset[];
  selected?: Preset;
  onChange: (p: Preset) => void;
}) {
  const languages = [...new Set(presets.map((p) => p.language))];
  return (
    <Field label="Language">
      <select
        className="input"
        aria-label="Language"
        value={selected?.language || ''}
        onChange={(e) => {
          const p =
            presets.find((p) => p.language === e.target.value && p.format === selected?.format) ||
            presets.find((p) => p.language === e.target.value);
          if (p) onChange(p);
        }}
      >
        {!selected && <option value="">Choose a language</option>}
        {languages.map((language) => (
          <option key={language} value={language}>
            {({ ru: 'Russian', en: 'English' } as Record<string, string>)[language] || language}
          </option>
        ))}
      </select>
    </Field>
  );
}
export function HostCountPicker({
  presets,
  selected,
  onChange,
}: {
  presets: Preset[];
  selected: Preset;
  onChange: (p: Preset) => void;
}): ReactNode {
  return (
    <div className="field">
      <span className="label">Number of hosts</span>
      <div className="seg" role="group" aria-label="Number of hosts">
        {(['solo', 'dialogue'] as const).map((format) => {
          const p = presets.find((p) => p.language === selected.language && p.format === format);
          return (
            <button
              key={format}
              type="button"
              className={selected.format === format ? 'on' : ''}
              aria-pressed={selected.format === format}
              disabled={!p}
              onClick={() => p && onChange(p)}
            >
              {format === 'solo' ? 'One host' : 'Two hosts'}
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function switchConfiguration(
  draft: ShowInput,
  next: Preset,
  spare: ShowCast | null,
  metadata: (id: string) => Voice | undefined,
  previous?: Preset,
): ShowInput {
  const defaults = next.default_cast;
  if (!defaults || !draft.cast)
    return { ...draft, preset_id: next.id, preset_hash: next.hash, cast: defaults };
  const current = draft.cast;
  const desired = next.format === 'dialogue' ? 2 : 1;
  const hosts = defaults.hosts.slice(0, desired).map((fallback, i) => {
    const h = current.hosts[i] || spare?.hosts[i] || fallback;
    // Only an untouched default follows a change between solo and dialogue.
    const prior = previous?.default_cast?.hosts[i];
    const useDefault =
      current.hosts.length !== desired &&
      prior?.manner_preset &&
      h.manner_preset === prior.manner_preset &&
      h.manner === prior.manner;
    const style = useDefault ? (desired === 2 && spare ? spare.hosts[i] : fallback) : h;
    const voice = metadata(h.voice_id);
    const useDefaultVoice = current.hosts.length !== desired && prior?.voice_id === h.voice_id;
    const compatible =
      (!!current.hosts[i] &&
        previous?.language === next.language &&
        previous?.voice_provider === next.voice_provider) ||
      (voice && (voice.language === null || voice.language?.split('-')[0] === next.language));
    return {
      ...h,
      manner: style.manner,
      manner_preset: style.manner_preset,
      role:
        desired === 1
          ? ('teller' as const)
          : i === 0 && current.hosts.length === 1
            ? spare?.hosts[0]?.role || fallback.role
            : h.role,
      voice_id:
        !useDefaultVoice && (compatible || defaults.hosts.some((h2) => h2.voice_id === h.voice_id))
          ? h.voice_id
          : fallback.voice_id,
    };
  });
  if (desired === 2 && hosts[0].role === hosts[1].role)
    hosts[1].role = hosts[0].role === 'teller' ? 'listener' : 'teller';
  return {
    ...draft,
    preset_id: next.id,
    preset_hash: next.hash,
    cast: {
      ...current,
      hosts,
      ...(desired === 2 && current.hosts.length === 1
        ? {
            relationship: spare?.relationship || defaults.relationship,
            relationship_preset: spare ? spare.relationship_preset : defaults.relationship_preset,
          }
        : {}),
    },
  };
}
