import { useMounted } from '../../lib/useMounted';
import { useEffect, useState, useRef } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useSession, useShows } from '../../lib/queries';
import { api } from '../../lib/api';
import type { ShowInput, ShowCast, Voice, Preset } from '../../lib/types';
import { coverStyle, Field, Section } from '../../components/Primitives';
import { LanguagePicker, HostCountPicker, switchConfiguration } from './ShowConfiguration';
import { CastEditor } from './casting/CastEditor';
import { clearDraft, draftKey, readDraft, saveDraft } from './showDraft';
import { AuditionPanel } from './casting/AuditionPanel';
import { Empty, ErrorNotice, Loading, Unavailable } from '../../components/Feedback';
export function ShowEditor() {
  const { id } = useParams();
  return <ShowEditorForm key={id || 'new'} id={id} />;
}
function ShowEditorForm({ id }: { id?: string }) {
  const mounted = useMounted();
  const [createId, setCreateId] = useState<string>(() => crypto.randomUUID());
  const shows = useShows(),
    session = useSession();
  const navigate = useNavigate(),
    client = useQueryClient();
  const original = shows.data?.find((s) => s.id === id);
  const [draft, setDraft] = useState<ShowInput | null>(null),
    [revision, setRevision] = useState<number>();
  const draftStorageKey = draftKey(session.data);
  const [draftError, setDraftError] = useState(false);
  const [saved, setSaved] = useState(false);
  const spareCast = useRef<ShowCast | null>(null);
  const [baseline, setBaseline] = useState<ShowInput | null>(null);
  useEffect(() => {
    if (draft || !session.data || !shows.data) return;
    const p = session.data.presets[0];
    if (original) {
      const selected = session.data.presets.find((p) => p.id === original.preset_id);
      const initial = { ...original, cast: original.cast || selected?.default_cast };
      setDraft(initial);
      setBaseline(initial);
      setRevision(original.revision);
    } else if (!id && p) {
      const initial = {
        name: '',
        description: '',
        audience: 'Curious adults without specialist knowledge.',
        minutes: 30,
        color: 0,
        preset_id: p.id,
        preset_hash: p.hash,
        cast: p.default_cast,
      };
      const stored = readDraft(draftStorageKey);
      const retained = stored && !shows.data.some((show) => show.id === stored.id) ? stored : null;
      if (retained) setCreateId(retained.id);
      setDraft(retained?.value || initial);
      setBaseline(initial);
    }
  }, [draft, original, id, session.data, shows.data]);
  const mutation = useMutation({
    mutationFn: () => api.saveShow(draft!, id, revision, createId),
    onSuccess: async (s) => {
      setSaved(true);
      if (!id) clearDraft(draftStorageKey, createId);
      await client.invalidateQueries({ queryKey: ['shows'] });
      if (mounted.current) navigate(`/show/${s.id}`);
    },
  });
  useEffect(() => {
    if (id || !draft || !draftStorageKey || saved) return;
    try {
      saveDraft(draftStorageKey, { version: 1, id: createId, value: draft });
      setDraftError(false);
    } catch {
      setDraftError(true);
    }
  }, [id, draft, draftStorageKey, createId, saved]);
  const dirty = !!draft && !saved && JSON.stringify(draft) !== JSON.stringify(baseline);
  useEffect(() => {
    if (!dirty || (!id && !draftError)) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [dirty, id, draftError]);
  if (shows.isPending || session.isPending)
    return (
      <div className="page narrow">
        <Loading />
      </div>
    );
  if (shows.error || session.error)
    return (
      <div className="page narrow">
        <ErrorNotice error={shows.error || session.error} />
      </div>
    );
  if (id && !original)
    return (
      <div className="page narrow">
        <Empty title="Show unavailable" />
      </div>
    );
  if (!draft)
    return (
      <div className="page narrow">
        <Empty title="No production profile configured">
          An operator needs to provision a supported language and voice profile before a show can be
          created.
        </Empty>
        <Link className="btn" to="/account">
          Installation details
        </Link>
      </div>
    );
  const preset = session.data!.presets.find(
    (p) => p.id === draft.preset_id && p.hash === draft.preset_hash,
  );
  function changeConfiguration(next: Preset) {
    if (draft!.cast?.hosts.length === 2) spareCast.current = draft!.cast;
    const metadata = (id: string) =>
      client
        .getQueriesData<Voice>({ queryKey: ['voice'] })
        .map(([, voice]) => voice)
        .find((voice) => voice?.id === id);
    setDraft(switchConfiguration(draft!, next, spareCast.current, metadata, preset));
  }
  const set = <K extends keyof ShowInput>(k: K, v: ShowInput[K]) => setDraft({ ...draft, [k]: v });
  return (
    <div className="page narrow">
      <div className="crumbs">
        <Link to={id ? `/show/${id}` : '/'}>{original?.name || 'Home'}</Link>
        <span>/</span>
        <span>{id ? 'Settings' : 'New show'}</span>
      </div>
      <h1>{id ? 'Show settings' : 'New show'}</h1>
      <p className="muted">
        {id
          ? 'These settings are used for every new episode of the show.'
          : 'Set this up once. Every episode of the show uses it.'}
      </p>
      {!id && (
        <p className={draftError ? 'note error' : 'small muted'} role="status">
          {draftError
            ? 'This draft could not be saved on this device. Keep this page open and enable browser storage to try the hosts.'
            : 'Draft saved on this device. You can leave and return through New show.'}
        </p>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
      >
        <fieldset disabled={mutation.isPending}>
          <Section title="Basics" lead="How the show is presented.">
            <div className="grid2">
              <Field label="Name">
                <input
                  className="input"
                  aria-label="Name"
                  maxLength={200}
                  required
                  value={draft.name}
                  onChange={(e) => set('name', e.target.value)}
                />
              </Field>
              <LanguagePicker
                presets={session.data!.presets}
                selected={preset}
                onChange={changeConfiguration}
              />
            </div>
            <Field label="Description">
              <input
                className="input"
                aria-label="Description"
                maxLength={2000}
                value={draft.description}
                onChange={(e) => set('description', e.target.value)}
              />
            </Field>
            <Field label="Cover colour">
              <div className="swatches">
                {[0, 1, 2, 3, 4, 5].map((c) => (
                  <button
                    type="button"
                    key={c}
                    aria-label={`Cover colour ${c + 1}`}
                    aria-pressed={draft.color === c}
                    className={`swatch ${draft.color === c ? 'on' : ''}`}
                    style={coverStyle(c)}
                    onClick={() => set('color', c)}
                  />
                ))}
              </div>
            </Field>
          </Section>
          <Section title="Audience" lead="The writer decides what to explain based on this.">
            <Field label="Who listens and what they already know">
              <textarea
                className="input"
                aria-label="Audience"
                required
                maxLength={10000}
                value={draft.audience}
                onChange={(e) => set('audience', e.target.value)}
              />
            </Field>
          </Section>
          {preset && draft.cast && (
            <CastEditor
              value={draft.cast}
              preset={preset}
              onChange={(cast) => set('cast', cast)}
              controls={
                <HostCountPicker
                  presets={session.data!.presets}
                  selected={preset}
                  onChange={changeConfiguration}
                />
              }
            />
          )}
          {preset && draft.cast && (
            <AuditionPanel
              contextId={id || createId}
              durable={!draftError}
              draft={draft}
              paid={!!session.data?.paid_previews}
              onApply={(values) => setDraft({ ...draft, ...values })}
            />
          )}
          <Section title="Length" lead="The usual target. You can change it for any episode.">
            <div className="seg">
              {[15, 30, 45, 60].map((m) => (
                <button
                  type="button"
                  key={m}
                  className={draft.minutes === m ? 'on' : ''}
                  aria-pressed={draft.minutes === m}
                  onClick={() => set('minutes', m)}
                >
                  {m} min
                </button>
              ))}
            </div>
            <Field
              label="Target minutes"
              hint="The runtime uses a ±10% planning range. Actual audio can differ."
            >
              <input
                type="number"
                className="input"
                aria-label="Target minutes"
                min={3}
                max={120}
                required
                value={draft.minutes}
                onChange={(e) => set('minutes', e.target.valueAsNumber)}
              />
            </Field>
          </Section>
          <Section title="Other show settings">
            <Unavailable>
              Style controls, editorial rules, pronunciation lists, strict length and approval
              checkpoints are planned. The production profile controls current editorial behaviour.
            </Unavailable>
          </Section>
          <ErrorNotice error={mutation.error} />
          <div className="save-bar">
            <div className="grow">
              Changes apply to new episodes. Started episodes keep their original settings.
            </div>
            <Link className="btn ghost" to={id ? `/show/${id}` : '/'}>
              Cancel
            </Link>
            <button type="submit" className="btn grad" disabled={mutation.isPending || !preset}>
              {mutation.isPending ? 'Saving…' : id ? 'Save changes' : 'Create show'}
            </button>
          </div>
        </fieldset>
      </form>
    </div>
  );
}
