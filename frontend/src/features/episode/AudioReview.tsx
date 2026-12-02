import type { UseQueryResult } from '@tanstack/react-query';
import type { Episode, Findings, Media } from '../../lib/types';
import { pending } from '../../lib/format';
import { ErrorNotice, Loading, Unavailable } from '../../components/Feedback';
import { SpotReview } from './review/SpotReview';
import { RepairProgress } from './review/RepairProgress';
import type { PlaybackPosition, PlaybackRequest } from './review/playback';
import './review/review.css';

export function AudioReview({
  episode: e,
  findings,
  media,
  identity,
  setSelected,
  playback,
  onPlayback,
  onRepair,
  repairEnabled,
}: {
  episode: Episode;
  findings: UseQueryResult<Findings, Error>;
  media?: Media;
  identity: string;
  setSelected: (ids: string[]) => void;
  playback: PlaybackPosition;
  onPlayback: (request: PlaybackRequest) => void;
  onRepair: () => void;
  repairEnabled: boolean;
}) {
  if (e.operation === 'repair' && pending(e)) return <RepairProgress episode={e} />;
  const candidates =
    findings.data?.candidates.filter(
      (f) => findings.data.matches_current_master && f.route !== 'recognition_variant',
    ) || [];
  const variants =
    findings.data?.candidates.filter(
      (f) => findings.data.matches_current_master && f.route === 'recognition_variant',
    ) || [];
  return (
    <section className="card task audio-review">
      {!e.verified_audio ? (
        <Unavailable>This recording hasn't been checked.</Unavailable>
      ) : findings.isPending ? (
        <Loading />
      ) : findings.error ? (
        <ErrorNotice error={findings.error} retry={() => void findings.refetch()} />
      ) : (
        <>
          {candidates.length ? (
            media ? (
              <SpotReview
                key={`${identity}:${media.audio_sha256}`}
                identity={identity}
                candidates={candidates}
                media={media}
                editable={e.status !== 'accepted' && findings.data.can_repair}
                busy={pending(e)}
                repairEnabled={repairEnabled}
                playback={playback}
                onPlayback={onPlayback}
                onSelection={setSelected}
                onRepair={onRepair}
              />
            ) : (
              <Loading />
            )
          ) : (
            <>
              <h2>Listening check</h2>
              <p className="small muted">
                {findings.data.matches_current_master
                  ? 'No flagged passages.'
                  : 'This recording includes corrections.'}
              </p>
            </>
          )}
          {variants.length > 0 && (
            <details className="spot-skip">
              <summary>{variants.length} recognition spelling variants skipped</summary>
              {variants.map((f) => (
                <p key={f.id}>
                  {f.expected} · {f.recognized}
                </p>
              ))}
            </details>
          )}
          {!!findings.data.repairs.length && (
            <details className="corrections">
              <summary>{findings.data.repairs.length} corrected passages</summary>
              {findings.data.repairs.map((r) => (
                <div className="corrected-passage" key={r.candidate_id}>
                  <p>{r.text}</p>
                  <span className="small muted">
                    {r.target_check?.heard_as_written ? '✓ Checked' : 'Listen to confirm'}
                  </span>
                </div>
              ))}
            </details>
          )}
        </>
      )}
    </section>
  );
}
