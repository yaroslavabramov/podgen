import { useMemo } from 'react';
import { Loading } from '../../components/Feedback';
import { fmt } from '../../lib/format';
import type { Media } from '../../lib/types';

export function AudioTranscript({
  media,
  loading,
  time,
  onJump,
}: {
  media?: Media;
  loading: boolean;
  time: number;
  onJump: (jump: { seconds: number }) => void;
}) {
  const lines = useMemo(() => {
    if (!media) return [];
    let end = media.duration;
    return media.utterances
      .map((u) => ({ ...u, end: 0 }))
      .reverse()
      .map((u) => {
        const row = { ...u, end };
        if (u.start_seconds !== null) end = u.start_seconds;
        return row;
      })
      .reverse();
  }, [media]);
  return (
    <section className="card">
      <div className="tabs">
        <span className="on">Script</span>
        {lines.some((u) => u.start_seconds !== null) && (
          <span className="small muted transcript-hint">Click a timed passage to listen</span>
        )}
      </div>
      <div className="transcript">
        {loading ? (
          <Loading />
        ) : (
          lines.map((u, i) => (
            <div
              className={`tl ${u.start_seconds !== null && time >= u.start_seconds && time < u.end ? 'on' : ''}`}
              key={u.utterance_id || i}
            >
              {u.start_seconds !== null ? (
                <button
                  className="tc"
                  onClick={() => onJump({ seconds: u.start_seconds! })}
                  aria-label={`Listen at ${fmt(u.start_seconds)}`}
                >
                  {fmt(u.start_seconds)}
                </button>
              ) : (
                <span />
              )}
              <div>
                <div className="who">{u.speaker}</div>
                <p>{u.text}</p>
              </div>
            </div>
          ))
        )}
      </div>
    </section>
  );
}
