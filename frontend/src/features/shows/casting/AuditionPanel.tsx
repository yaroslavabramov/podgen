import { useInfiniteQuery } from '@tanstack/react-query';
import { api } from '../../../lib/api';
import type { ShowCast, ShowInput } from '../../../lib/types';
import { Section } from '../../../components/Primitives';
import { ErrorNotice, Loading } from '../../../components/Feedback';
import { AuditionStatus, useAudition } from './useAudition';

function signature(cast: ShowCast | undefined | null) {
  return (
    cast &&
    JSON.stringify({
      relationship: cast.relationship,
      hosts: cast.hosts.map(({ id, name, role, manner, voice_id }) => ({
        id,
        name,
        role,
        manner,
        voice_id,
      })),
    })
  );
}
export function AuditionPanel({
  draft,
  contextId,
  paid,
  onApply,
}: {
  draft: ShowInput;
  contextId: string;
  paid: boolean;
  onApply: (value: Partial<ShowInput>) => void;
}) {
  const audition = useAudition(() => api.prepareAudition(draft, contextId), paid);
  const history = useInfiniteQuery({
    queryKey: ['auditions', contextId],
    queryFn: ({ pageParam }) => api.auditions(contextId, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: (q) =>
      q.state.data?.pages
        .flatMap((p) => p.items)
        .some((a) => ['queued', 'running'].includes(a.status))
        ? 1500
        : false,
  });
  const rows =
    history.data?.pages
      .flatMap((p) => p.items)
      .filter((a) => a.settings.kind !== 'voice' && a.settings.preset_id === draft.preset_id) || [];
  const valid =
    !!draft.cast &&
    draft.cast.hosts.every((h) => h.name.trim() && h.manner.trim()) &&
    new Set(draft.cast.hosts.map((h) => h.name.trim().toLocaleLowerCase())).size ===
      draft.cast.hosts.length &&
    !!draft.audience.trim() &&
    !!draft.cast.relationship.trim();
  return (
    <Section
      title="Try the hosts"
      lead="Hear a short conversation before saving. The sample uses a fictional story about missing the last train, so you can compare different settings on the same material."
    >
      <button
        type="button"
        className="btn grad"
        disabled={!valid || audition.pending}
        onClick={audition.run}
      >
        {audition.pending ? 'Preparing…' : 'Try these settings'}
      </button>
      <p className="small muted">
        You’ll see the spending limit before generation starts. Saving these settings does not
        require a paid audition.
      </p>
      <ErrorNotice error={audition.error} />
      {audition.confirmation}
      {history.isPending && <Loading />}
      <ErrorNotice error={history.error} retry={() => void history.refetch()} />
      <div className="audition-history">
        {rows.map((a) => {
          const current =
            signature(a.settings.cast) === signature(draft.cast) &&
            a.settings.preset_hash === draft.preset_hash &&
            a.settings.audience === draft.audience;
          return (
            <article key={a.id} className="audition-result">
              <div className="row spread">
                <b>{a.settings.cast?.hosts.map((h) => h.name).join(' & ')}</b>
                <span className={`chip ${current ? 'ok' : ''}`}>
                  {current ? 'Current settings' : 'Other settings'}
                </span>
              </div>
              <p className="small muted">
                {new Date(a.created_at).toLocaleString()} · {a.settings.cast?.relationship}
              </p>
              {!current && a.settings.cast && (
                <button
                  type="button"
                  className="btn sm"
                  onClick={() => onApply({ cast: a.settings.cast, audience: a.settings.audience })}
                >
                  Use these settings
                </button>
              )}
              <AuditionStatus value={a} />
              {a.status === 'interrupted' && (
                <button
                  type="button"
                  className="btn sm"
                  disabled={audition.pending}
                  onClick={() => audition.resume(a)}
                >
                  Continue saved audition
                </button>
              )}
              {a.cost && (
                <p className="small muted">
                  Usage estimate: $
                  {(Number(a.cost.audio_usd) + Number(a.cost.text_usd || 0)).toFixed(4)}
                </p>
              )}
              {a.utterances && (
                <details>
                  <summary>Read the conversation</summary>
                  {a.utterances.map((u, i) => (
                    <div className="audition-line" key={i}>
                      <b>{u.speaker}</b>
                      <p>{u.text}</p>
                    </div>
                  ))}
                </details>
              )}
            </article>
          );
        })}
      </div>
      {history.hasNextPage && (
        <button
          type="button"
          className="btn"
          disabled={history.isFetchingNextPage}
          onClick={() => void history.fetchNextPage()}
        >
          More auditions
        </button>
      )}
    </Section>
  );
}
