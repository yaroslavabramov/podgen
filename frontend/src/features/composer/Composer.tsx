import { useMounted } from '../../lib/useMounted';
import { useEffect, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useSession, useShows } from '../../lib/queries';
import { api } from '../../lib/api';
import { Cover, Field, Section } from '../../components/Primitives';
import { Empty, ErrorNotice, Loading, Unavailable } from '../../components/Feedback';
import { StorytellerPicker } from './StorytellerPicker';
const key = 'podgen-unsent-brief/1';
interface Draft {
  id: string;
  show: string;
  topic: string;
  minutes: number;
  cutoff: string;
  storyteller?: string;
}
function restore(): Draft | null {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) || 'null');
    if (!value || typeof value !== 'object') return null;
    const d = value as Partial<Draft>;
    if (
      typeof d.id !== 'string' ||
      !/^[-0-9a-f]{36}$/i.test(d.id) ||
      typeof d.show !== 'string' ||
      typeof d.topic !== 'string' ||
      typeof d.minutes !== 'number' ||
      !Number.isInteger(d.minutes) ||
      d.minutes < 3 ||
      d.minutes > 120 ||
      typeof d.cutoff !== 'string' ||
      !/^\d{4}-\d{2}-\d{2}$/.test(d.cutoff)
    )
      return null;
    return d as Draft;
  } catch {
    return null;
  }
}
export function Composer() {
  const mounted = useMounted();
  const shows = useShows(),
    session = useSession(),
    [params] = useSearchParams(),
    navigate = useNavigate(),
    client = useQueryClient();
  const [draft, setDraft] = useState<Draft | null>(null);
  useEffect(() => {
    if (draft || !shows.data?.length) return;
    const previous = restore(),
      selected =
        shows.data.find((s) => s.id === params.get('show')) ||
        shows.data.find((s) => s.id === previous?.show) ||
        shows.data[0];
    const minutes = Number(params.get('minutes'));
    setDraft({
      id:
        !params.get('topic') && previous?.show === selected.id ? previous.id : crypto.randomUUID(),
      storyteller: previous?.show === selected.id ? previous.storyteller : undefined,
      cutoff: previous?.cutoff || new Date().toISOString().slice(0, 10),
      show: selected.id,
      topic: params.get('topic') || previous?.topic || '',
      minutes:
        minutes >= 3 && minutes <= 120
          ? minutes
          : previous?.show === selected.id
            ? previous.minutes
            : selected.minutes,
    });
  }, [draft, shows.data, params]);
  useEffect(() => {
    if (draft)
      try {
        localStorage.setItem(key, JSON.stringify(draft));
      } catch {
        /* An unsent brief remains in component state when storage is disabled. */
      }
  }, [draft]);
  const show = shows.data?.find((s) => s.id === draft?.show),
    preset = session.data?.presets.find(
      (p) => p.id === show?.preset_id && p.hash === show?.preset_hash,
    );
  const cast = show?.cast || preset?.default_cast;
  const storyteller =
    cast?.hosts.length === 2
      ? cast.hosts.find((h) => h.id === draft?.storyteller)?.id ||
        cast.hosts.find((h) => h.role === 'teller')?.id
      : undefined;
  const mutation = useMutation({
    mutationFn: () =>
      api.startEpisode({
        run_id: draft!.id,
        show_id: show!.id,
        show_revision: show!.revision,
        topic: draft!.topic.trim(),
        minutes: draft!.minutes,
        knowledge_cutoff: draft!.cutoff,
        storyteller_id: storyteller,
      }),
    onSuccess: async (e) => {
      try {
        localStorage.removeItem(key);
      } catch {
        /* Optional draft persistence. */
      }
      await client.invalidateQueries({ queryKey: ['episodes'] });
      if (mounted.current) navigate(`/e/${e.run_id}`);
    },
  });
  if (shows.isPending || session.isPending)
    return (
      <div className="page">
        <Loading />
      </div>
    );
  if (shows.error || session.error)
    return (
      <div className="page">
        <ErrorNotice error={shows.error || session.error} />
      </div>
    );
  if (!shows.data?.length)
    return (
      <div className="page">
        <Empty title="Create a show first">
          <p>Your show keeps the audience, hosts and usual length together.</p>
          <Link className="btn grad" to="/new-show">
            Create a show
          </Link>
        </Empty>
      </div>
    );
  if (!draft || !show)
    return (
      <div className="page">
        <Loading />
      </div>
    );
  const examples = [
    'Why did the Library of Alexandria really decline?',
    'How was the longitude problem solved?',
    'Who actually cracked the Maya script?',
  ];
  const change = (values: Partial<Draft>) =>
    setDraft({ ...draft, ...values, id: crypto.randomUUID() });
  return (
    <div className="page">
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
      >
        <fieldset disabled={mutation.isPending}>
          <div className="show-pick">
            {shows.data.map((s) => (
              <button
                type="button"
                key={s.id}
                aria-pressed={s.id === show.id}
                className={s.id === show.id ? 'on' : ''}
                onClick={() => change({ show: s.id, minutes: s.minutes, storyteller: undefined })}
              >
                <Cover name={s.name} color={s.color} />
                {s.name}
              </button>
            ))}
          </div>
          <h1>What should the episode answer?</h1>
          <div className="sub">
            One clear question works best. Podgen researches, writes, fact-checks and records it.
          </div>
          <div className="ask">
            <textarea
              aria-label="Episode question"
              maxLength={10000}
              required
              placeholder="How did scholars crack Egyptian hieroglyphs, and why did it take so long?"
              value={draft.topic}
              onChange={(e) => change({ topic: e.target.value })}
            />
          </div>
          <div className="examples">
            {examples.map((x) => (
              <button
                type="button"
                className="example"
                key={x}
                onClick={() => change({ topic: x })}
              >
                {x}
              </button>
            ))}
          </div>
          {cast?.hosts.length === 2 && storyteller && (
            <StorytellerPicker
              cast={cast}
              selected={storyteller}
              onChange={(id) => change({ storyteller: id })}
            />
          )}
          <div className="from-show">
            <Cover name={show.name} color={show.color} />
            <div className="grow">
              <b>{show.name}</b> ·{' '}
              {(show.cast?.hosts || preset?.hosts)?.map((h) => h.name).join(' & ')} ·{' '}
              {preset?.language}
            </div>
            <Link className="small muted" to={`/show/${show.id}/settings`}>
              Show settings
            </Link>
          </div>
          <Section
            title="Length"
            lead="A target for the story; actual recording length may differ."
          >
            <div className="seg">
              {[15, 30, 45, 60].map((m) => (
                <button
                  type="button"
                  key={m}
                  aria-pressed={draft.minutes === m}
                  className={draft.minutes === m ? 'on' : ''}
                  onClick={() => change({ minutes: m })}
                >
                  {m} min
                </button>
              ))}
            </div>
            <Field label="Target minutes">
              <input
                className="input"
                type="number"
                aria-label="Target minutes"
                required
                min={3}
                max={120}
                value={draft.minutes}
                onChange={(e) => change({ minutes: e.target.valueAsNumber })}
              />
            </Field>
          </Section>
          <Section title="Research and review">
            <p className="small muted">
              Podgen searches the web, retains sources and performs separate editorial and factual
              readings. Your audience settings are inherited from the show.
            </p>
            <Unavailable>
              Uploads, supplied-only research and user approval of the plan or script are not
              available yet.
            </Unavailable>
          </Section>
          {!preset && (
            <Unavailable>
              The show’s production profile changed or is unavailable. Update its settings before
              preparing an episode.
            </Unavailable>
          )}
          {!session.data?.paid_actions && (
            <Unavailable>Episode generation is disabled on this installation.</Unavailable>
          )}
          <ErrorNotice error={mutation.error} />
          <div className="launch">
            <div className="grow">
              <b>Generate your episode</b>
              <div className="small muted">
                Starts paid research, writing and recording with these settings.
              </div>
            </div>
            <button
              className="btn grad lg"
              disabled={
                mutation.isPending || !preset || !draft.topic.trim() || !session.data?.paid_actions
              }
              type="submit"
            >
              {mutation.isPending ? 'Starting…' : 'Generate episode'}
            </button>
          </div>
        </fieldset>
      </form>
    </div>
  );
}
