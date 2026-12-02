import { useEffect, useRef } from 'react';
import type { Finding, Media } from '../../../lib/types';
import { fmt } from '../../../lib/format';
import { SpotCard } from './SpotCard';
import { useSpotReview } from './useSpotReview';
import type { PlaybackPosition, PlaybackRequest } from './playback';

export function SpotReview({
  identity,
  candidates,
  media,
  editable,
  busy,
  repairEnabled,
  playback,
  onPlayback,
  onSelection,
  onRepair,
  newTakes = false,
  reviewVersion,
}: {
  identity: string;
  candidates: Finding[];
  media: Media;
  editable: boolean;
  busy: boolean;
  repairEnabled: boolean;
  playback: PlaybackPosition;
  onPlayback: (request: PlaybackRequest) => void;
  onSelection: (ids: string[]) => void;
  onRepair: () => void;
  newTakes?: boolean;
  reviewVersion?: string;
}) {
  const review = useSpotReview(identity, reviewVersion || media.audio_sha256, candidates);
  const selection = review.defects.join(',');
  useEffect(() => {
    onSelection(selection ? selection.split(',') : []);
  }, [selection, onSelection]);
  const index = candidates.findIndex((f) => f.id === review.active?.id);
  const dots = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = dots.current;
    const current = box?.querySelector<HTMLButtonElement>('[aria-current="step"]');
    if (box && current)
      box.scrollLeft =
        current.offsetLeft - box.offsetLeft - box.clientWidth / 2 + current.clientWidth / 2;
  }, [index]);
  function navigate(id: string | null) {
    const next = candidates.find((f) => f.id === id);
    onPlayback({
      seconds: next
        ? Math.max(0, next.start_seconds - (next.context_seconds ?? 3))
        : playback.seconds,
      play: false,
    });
    review.setCurrent(id);
  }
  return (
    <>
      <div className="task-head">
        <h2>{newTakes ? 'Check the new takes' : 'Check what may sound wrong'}</h2>
        <div ref={dots} className="dots" aria-label="Flagged spots">
          {candidates.map((f, i) => (
            <button
              key={f.id}
              className={`${review.verdicts[f.id] || ''} ${f.id === review.active?.id ? 'cur' : ''}`}
              aria-label={`Spot ${i + 1} at ${fmt(f.start_seconds)}${review.verdicts[f.id] === 'ok' ? ', sounds fine' : review.verdicts[f.id] === 'defect' ? ', re-record' : ''}`}
              aria-current={f.id === review.active?.id ? 'step' : undefined}
              onClick={() => navigate(f.id)}
            />
          ))}
        </div>
      </div>
      {review.active ? (
        <>
          <SpotCard
            key={review.active.id}
            finding={review.active}
            newTake={newTakes}
            index={index}
            total={candidates.length}
            media={media}
            playback={playback}
            onPlayback={onPlayback}
            editable={editable && !busy}
            verdict={review.verdicts[review.active.id]}
            onAnswer={(verdict) => {
              navigate(review.answer(review.active!.id, verdict));
            }}
          />
          <div className="task-nav">
            <button
              className="link-btn"
              disabled={index === 0}
              onClick={() => navigate(candidates[index - 1].id)}
            >
              ← Previous
            </button>
            <span className="small muted" role="status">
              {review.checked} of {candidates.length} checked
            </span>
            <button
              className="link-btn"
              onClick={() => navigate(candidates[index + 1]?.id || null)}
            >
              {index === candidates.length - 1 ? 'Summary →' : 'Skip →'}
            </button>
          </div>
        </>
      ) : (
        <div className="done-card">
          <div className="ready-badge">
            {review.defects.length ? '↻' : review.checked === candidates.length ? '✓' : '…'}
          </div>
          <div className="big">
            {review.defects.length
              ? `${review.defects.length} ${review.defects.length === 1 ? 'spot' : 'spots'} to re-record`
              : review.checked === candidates.length
                ? 'Everything sounds right'
                : `${candidates.length - review.checked} spots left to check`}
          </div>
          {editable && review.defects.length > 0 && (
            <button className="btn grad lg" disabled={!repairEnabled || busy} onClick={onRepair}>
              Re-record {review.defects.length} {review.defects.length === 1 ? 'spot' : 'spots'}
            </button>
          )}
          {review.checked < candidates.length && (
            <button
              className="btn"
              onClick={() => navigate(candidates.find((f) => !review.verdicts[f.id])!.id)}
            >
              Continue checking
            </button>
          )}
          <div className="recap">
            {candidates.map((f, i) => (
              <button key={f.id} onClick={() => navigate(f.id)}>
                <span
                  className={review.verdicts[f.id] === 'defect' ? 'review-defect' : 'review-ok'}
                >
                  {review.verdicts[f.id] === 'defect'
                    ? '✕'
                    : review.verdicts[f.id] === 'ok'
                      ? '✓'
                      : '—'}
                </span>
                <span className="mono muted">{fmt(f.start_seconds)}</span>
                <span className="grow">{f.expected || f.recognized || `Spot ${i + 1}`}</span>
                <span className="muted">Review</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </>
  );
}
