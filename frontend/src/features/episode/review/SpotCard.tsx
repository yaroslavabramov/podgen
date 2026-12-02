import { useEffect, useId } from 'react';
import { fmt } from '../../../lib/format';
import type { Finding, Media } from '../../../lib/types';
import type { PlaybackPosition, PlaybackRequest } from './playback';
import type { Verdict } from './useSpotReview';
import { spotPassage, passageExcerpt } from './passage';

export function SpotCard({
  finding: f,
  index,
  total,
  media,
  playback,
  onPlayback,
  onAnswer,
  editable,
  verdict,
  newTake = false,
}: {
  finding: Finding;
  index: number;
  total: number;
  media: Media;
  playback: PlaybackPosition;
  onPlayback: (request: PlaybackRequest) => void;
  onAnswer: (verdict: Verdict) => void;
  editable: boolean;
  verdict?: Verdict;
  newTake?: boolean;
}) {
  const titleId = useId();
  const start = Math.max(0, f.start_seconds - (f.context_seconds ?? 3));
  const end = Math.min(
    media.duration,
    Math.max(f.end_seconds, f.start_seconds + 1) + (f.context_seconds ?? 3),
  );
  const length = Math.max(0, end - start);
  const elapsed = Math.max(0, Math.min(length, playback.seconds - start));
  const inClip = playback.seconds >= start && playback.seconds < end;
  const playing = playback.playing && inClip;
  const source = spotPassage(f, media);
  const passage = newTake
    ? { speaker: source.speaker, before: f.expected, marked: '', after: '' }
    : passageExcerpt(source);
  function toggle() {
    if (playing) onPlayback({ seconds: playback.seconds, play: false });
    else
      onPlayback({
        seconds: inClip && elapsed < length ? playback.seconds : start,
        endSeconds: end,
        play: true,
      });
  }
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (
        event.repeat ||
        event.ctrlKey ||
        event.metaKey ||
        event.altKey ||
        target?.closest('input,textarea,select,[contenteditable="true"],dialog[open]')
      )
        return;
      if (event.code === 'Space') {
        if (target?.closest('button,a')) return;
        event.preventDefault();
        toggle();
      } else if (editable && ['y', 'n'].includes(event.key.toLowerCase())) {
        event.preventDefault();
        onAnswer(event.key.toLowerCase() === 'y' ? 'ok' : 'defect');
      }
    }
    document.addEventListener('keydown', shortcut);
    return () => document.removeEventListener('keydown', shortcut);
  });
  return (
    <div className="spot-card" aria-labelledby={titleId}>
      <div className="spot-meta" id={titleId}>
        <b>
          {index + 1} of {total}
        </b>
        <span>·</span>
        <span className="mono">{fmt(f.start_seconds)}</span>
        {passage.speaker && (
          <>
            <span>·</span>
            <span>{passage.speaker}</span>
          </>
        )}
        {newTake && <span className="chip ok">New take</span>}
      </div>
      <div className="spot-play">
        <button
          className={`play ${playing ? 'on' : ''}`}
          aria-label={playing ? 'Pause fragment' : 'Play fragment'}
          onClick={toggle}
        >
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            {playing ? <path d="M6 4h4v16H6zm8 0h4v16h-4z" /> : <path d="m8 4 13 8-13 8z" />}
          </svg>
        </button>
        <div className="grow">
          <div className="said">
            {passage.before}
            {!f.expected && f.recognized ? (
              <>
                {/[\p{L}\p{N}]$/u.test(passage.before) && ' '}
                <mark className="extra-words" aria-label="Extra words">
                  {f.recognized}
                </mark>
                {/^[\p{L}\p{N}]/u.test(passage.after) && ' '}
              </>
            ) : (
              passage.marked && <mark>{passage.marked}</mark>
            )}
            {passage.after}
          </div>
          <div className="clipbar">
            <input
              type="range"
              aria-label="Seek fragment"
              min={0}
              max={length}
              step={0.1}
              value={elapsed}
              onChange={(e) =>
                onPlayback({
                  seconds: start + Number(e.target.value),
                  endSeconds: end,
                  play: playing,
                })
              }
            />
            <span>
              {fmt(elapsed)} / {fmt(length)}
            </span>
            <kbd>Space</kbd>
          </div>
        </div>
      </div>
      <div className="why">
        <span className="i" aria-hidden="true">
          i
        </span>
        <span>
          {newTake
            ? 'This line was recorded again. Listen to the new take.'
            : !f.recognized
              ? 'No speech was recognized here.'
              : !f.expected
                ? 'These words were recognized in the recording but are absent from the script.'
                : f.expected === f.recognized
                  ? 'The listening check flagged this passage. Listen to confirm.'
                  : 'The recognized words differ from the script.'}
        </span>
      </div>
      {!newTake && f.recognized && f.expected && (
        <div className="heard">Podgen heard: “{f.recognized}”</div>
      )}
      {editable && (
        <>
          <div className="ask-q">
            {!f.expected ? (
              'Should these words be here?'
            ) : (
              <>Did {passage.speaker || 'the host'} say it right?</>
            )}
          </div>
          <div className="answers">
            <button
              className={`answer bad ${verdict === 'defect' ? 'on' : ''}`}
              aria-pressed={verdict === 'defect'}
              onClick={() => onAnswer('defect')}
            >
              ✕ No, re-record it <kbd>N</kbd>
            </button>
            <button
              className={`answer good ${verdict === 'ok' ? 'on' : ''}`}
              aria-pressed={verdict === 'ok'}
              onClick={() => onAnswer('ok')}
            >
              ✓ Yes, sounds fine <kbd>Y</kbd>
            </button>
          </div>
        </>
      )}
    </div>
  );
}
