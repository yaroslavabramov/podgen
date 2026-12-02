import { useEffect, useRef, useState } from 'react';
import { audioUrl } from '../../lib/api';
import { fmt } from '../../lib/format';
import { Cover } from '../../components/Primitives';
import type { Episode, Media, Finding } from '../../lib/types';
import type { PlaybackRequest } from './review/playback';
export function AudioPlayer({
  episode,
  color = 0,
  jump,
  media,
  marks = [],
  onTime,
  onPlaying,
}: {
  episode: Pick<Episode, 'run_id' | 'revision' | 'topic' | 'status'>;
  color?: number;
  jump: PlaybackRequest | null;
  media?: Media;
  marks?: Finding[];
  onTime: (seconds: number) => void;
  onPlaying?: (playing: boolean) => void;
}) {
  const ref = useRef<HTMLAudioElement>(null),
    [playing, setPlaying] = useState(false),
    [time, setTime] = useState(0),
    [duration, setDuration] = useState(0),
    [error, setError] = useState('');
  const clipEnd = useRef<number | null>(null);
  async function play(audio: HTMLAudioElement) {
    try {
      await audio.play();
      setError('');
    } catch (failure) {
      if (failure instanceof DOMException && failure.name === 'AbortError' && audio.paused) return;
      setError('Playback could not start. Check the connection and try again.');
    }
  }
  useEffect(() => {
    const audio = ref.current;
    if (!jump || !audio || duration <= 0) return;
    clipEnd.current = jump.endSeconds === undefined ? null : Math.min(duration, jump.endSeconds);
    audio.currentTime = Math.min(duration, Math.max(0, jump.seconds));
    setTime(audio.currentTime);
    onTime(audio.currentTime);
    if (jump.play === true) void play(audio);
    else if (jump.play === false) audio.pause();
  }, [jump, duration]);
  const seek = (t: number) => {
    clipEnd.current = null;
    if (ref.current) ref.current.currentTime = Math.min(duration, Math.max(0, t));
  };
  function toggle() {
    const audio = ref.current!;
    clipEnd.current = null;
    if (audio.paused) void play(audio);
    else audio.pause();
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
          onTimeUpdate={(e) => {
            const audio = e.currentTarget;
            if (clipEnd.current !== null && audio.currentTime >= clipEnd.current) {
              const end = clipEnd.current;
              clipEnd.current = null;
              audio.pause();
              audio.currentTime = end;
            }
            setTime(audio.currentTime);
            onTime(audio.currentTime);
          }}
          onPlay={() => {
            setPlaying(true);
            onPlaying?.(true);
          }}
          onPause={() => {
            setPlaying(false);
            onPlaying?.(false);
          }}
          onEnded={() => {
            setPlaying(false);
            onPlaying?.(false);
          }}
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
            <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
              {playing ? <path d="M6 4h4v16H6zm8 0h4v16h-4z" /> : <path d="m8 4 13 8-13 8z" />}
            </svg>
          </button>
          <div className="grow">
            <div className="small muted">
              {episode.status === 'accepted' ? 'Accepted recording' : 'Ready to listen'}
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
        <div
          className="wave"
          role="slider"
          tabIndex={0}
          aria-label="Seek audio"
          aria-valuemin={0}
          aria-valuemax={duration || media?.duration || 0}
          aria-valuenow={time}
          aria-valuetext={`${fmt(time)} of ${fmt(duration || media?.duration || 0)}`}
          onClick={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            seek(((e.clientX - box.left) / box.width) * duration);
          }}
          onKeyDown={(e) => {
            if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) {
              e.preventDefault();
              seek(
                e.key === 'Home'
                  ? 0
                  : e.key === 'End'
                    ? duration
                    : time + (e.key === 'ArrowRight' ? 5 : -5),
              );
            }
          }}
        >
          {media?.peaks.map((height, i) => (
            <i
              key={i}
              className={i / media.peaks.length < time / (duration || media.duration) ? 'p' : ''}
              style={{ height: `${Math.max(3, height * 54)}px` }}
            />
          ))}
          {(episode.status === 'accepted' ? [] : marks).map((m) => (
            <span
              key={m.id}
              className="mark"
              title={`Flagged spot at ${fmt(m.start_seconds)}`}
              style={{ left: `${(m.start_seconds / (duration || media?.duration || 1)) * 100}%` }}
            />
          ))}
          <span className="head" style={{ left: `${duration ? (time / duration) * 100 : 0}%` }} />
        </div>
        {error && (
          <div role="alert" className="note error">
            {error}
          </div>
        )}
      </div>
    </div>
  );
}
