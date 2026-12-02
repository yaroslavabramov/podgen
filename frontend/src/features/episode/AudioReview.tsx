import type { UseQueryResult } from '@tanstack/react-query';
import type { Episode, Findings, Media } from '../../lib/types';
import { pending } from '../../lib/format';
import { ErrorNotice, Loading, Unavailable } from '../../components/Feedback';
import { SpotReview } from './review/SpotReview';
import { reviewFindings } from './review/findings';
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
  const review = reviewFindings(findings.data);
  const candidates = review.candidates;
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
          {!review.available ? (
            <Unavailable>Could not load the new takes. Reload to try again.</Unavailable>
          ) : candidates.length ? (
            media && (!review.newTakes || media.audio_sha256 === review.master) ? (
              <SpotReview
                key={`${identity}:${review.version || media.audio_sha256}`}
                identity={review.newTakes ? `${identity}:new-takes` : identity}
                reviewVersion={review.version || undefined}
                candidates={candidates}
                newTakes={review.newTakes}
                media={media}
                editable={e.status !== 'accepted' && review.canRepair}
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
        </>
      )}
    </section>
  );
}
