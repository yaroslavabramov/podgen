import { useEffect, useRef, useState } from 'react';
import { audioUrl } from '../../lib/api';
import { fmt } from '../../lib/format';
import { Cover } from '../../components/Primitives';
import type { Episode } from '../../lib/types';
export function AudioPlayer({
  episode,
  color = 0,
  jump,
}: {
  episode: Episode;
  color?: number;
  jump: { seconds: number } | null;
}) {
  const ref = useRef<HTMLAudioElement>(null),
    [playing, setPlaying] = useState(false),
    [time, setTime] = useState(0),
    [duration, setDuration] = useState(0),
    [error, setError] = useState('');
  useEffect(() => {
    if (jump && ref.current) ref.current.currentTime = jump.seconds;
  }, [jump]);
  const seek = (t: number) => {
    if (ref.current) ref.current.currentTime = Math.min(duration, Math.max(0, t));
  };
  async function toggle() {
    const audio = ref.current!;
    if (audio.paused) {
      try {
        await audio.play();
        setError('');
      } catch {
        setError('Playback could not start. Check the connection and try again.');
      }
    } else audio.pause();
  }
  return (
    <div className="card player">
      <Cover name={episode.topic} color={color} />
      <div className="player-body">
        <audio
          ref={ref}
          src={audioUrl(episode)}
          preload="metadata"
          onLoadedMetadata={(e) => setDuration(e.currentTarget.duration)}
          onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => setPlaying(false)}
          onError={() =>
            setError('Audio is unavailable or this version changed. Reload the episode to retry.')
          }
        />
        <div className="player-top">
          <button
            className="play"
            aria-label={playing ? 'Pause audio' : 'Play audio'}
            onClick={() => void toggle()}
          >
            {playing ? 'Ⅱ' : '▶'}
          </button>
          <div className="grow">
            <div className="small muted">
              Current master · {episode.status === 'accepted' ? 'Accepted' : 'Awaiting your review'}
            </div>
            <div className="now-act">{episode.topic}</div>
          </div>
          <div className="ctrls">
            <span className="time" aria-live="off">
              {fmt(time)} / {fmt(duration)}
            </span>
            <button
              className="btn sm ghost"
              aria-label="Back 15 seconds"
              onClick={() => seek(time - 15)}
            >
              −15
            </button>
            <button
              className="btn sm ghost"
              aria-label="Forward 15 seconds"
              onClick={() => seek(time + 15)}
            >
              +15
            </button>
            <select
              aria-label="Playback speed"
              className="speed"
              onChange={(e) => {
                ref.current!.playbackRate = Number(e.target.value);
              }}
              defaultValue="1"
            >
              {[0.75, 1, 1.25, 1.5, 2].map((v) => (
                <option key={v} value={v}>
                  {v}×
                </option>
              ))}
            </select>
          </div>
        </div>
        <input
          className="audio-seek"
          type="range"
          aria-label="Seek audio"
          min={0}
          max={duration || 0}
          step={0.1}
          value={time}
          disabled={!duration}
          onChange={(e) => seek(Number(e.target.value))}
        />
        {error && (
          <div role="alert" className="note error">
            {error}
          </div>
        )}
      </div>
    </div>
  );
}
