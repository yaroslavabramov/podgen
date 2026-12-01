import { useEffect, useRef, useState } from 'react';

export function VoiceSamplePlayer({ src, name }: { src: string; name: string }) {
  const ref = useRef<HTMLAudioElement>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const audio = ref.current!;
    return () => audio.pause();
  }, []);
  return (
    <div className="voice-result">
      <audio
        ref={ref}
        controls
        autoPlay
        preload="auto"
        aria-label={`${name} sample`}
        className="audition-audio"
        src={src}
        onError={() => setError(true)}
        onCanPlay={() => setError(false)}
      />
      {error && (
        <p className="note error" role="alert">
          Could not load this sample. Try listening again.
        </p>
      )}
    </div>
  );
}
