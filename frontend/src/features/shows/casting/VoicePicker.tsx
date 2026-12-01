import { useEffect, useState } from 'react';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { api } from '../../../lib/api';
import type { Preset, Voice } from '../../../lib/types';
import { Dialog } from '../../../components/Primitives';
import { ErrorNotice, Loading } from '../../../components/Feedback';
import { VoiceSamplePlayer } from './VoiceSamplePlayer';

export function VoiceButton({
  preset,
  id,
  onChange,
}: {
  preset: Preset;
  id: string;
  onChange: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const voice = useQuery({
    queryKey: ['voice', preset.id, id],
    queryFn: () => api.voice(preset.id, id),
    staleTime: 60000,
  });
  return (
    <>
      <button className="btn voice-select" type="button" onClick={() => setOpen(true)}>
        {voice.data?.name || id}
        <span aria-hidden="true">›</span>
      </button>
      {open && (
        <VoicePicker
          preset={preset}
          selected={id}
          onSelect={(value) => {
            onChange(value);
            setOpen(false);
          }}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}
function VoicePicker({
  preset,
  selected,
  onSelect,
  onClose,
}: {
  preset: Preset;
  selected: string;
  onSelect: (id: string) => void;
  onClose: () => void;
}) {
  const [search, setSearch] = useState(''),
    [query, setQuery] = useState(''),
    [sample, setSample] = useState<{ voice: Voice; play: number } | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setQuery(search), 250);
    return () => clearTimeout(t);
  }, [search]);
  const data = useInfiniteQuery({
    queryKey: ['voices', preset.id, query],
    queryFn: ({ pageParam }) => api.voices(preset.id, query, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    staleTime: 60000,
  });
  return (
    <Dialog title="Choose a voice" onClose={onClose}>
      <input
        className="input"
        aria-label="Search voices"
        placeholder="Search voices"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      <p className="small muted">Listen to a voice sample, then choose the voice for your host.</p>
      {data.isPending ? (
        <Loading />
      ) : data.error ? (
        <ErrorNotice error={data.error} retry={() => void data.refetch()} />
      ) : (
        <div className="voice-list">
          {data.data.pages
            .flatMap((page) => page.items)
            .map((v) => (
              <article className={`voice-option ${v.id === selected ? 'selected' : ''}`} key={v.id}>
                <div>
                  <b>{v.name}</b>
                  <p className="small muted">{v.description}</p>
                </div>
                <div className="row">
                  <button
                    className="btn sm"
                    type="button"
                    disabled={!v.has_sample || !v.sample_url}
                    onClick={() => {
                      setSample((previous) => ({ voice: v, play: (previous?.play || 0) + 1 }));
                    }}
                  >
                    {v.has_sample ? 'Listen' : 'Sample unavailable'}
                  </button>
                  <button
                    className="btn sm white"
                    type="button"
                    aria-pressed={v.id === selected}
                    onClick={() => onSelect(v.id)}
                  >
                    {v.id === selected ? 'Selected' : 'Choose'}
                  </button>
                </div>
                {sample?.voice.id === v.id && sample.voice.sample_url && (
                  <VoiceSamplePlayer
                    key={sample.play}
                    src={sample.voice.sample_url}
                    name={v.name}
                  />
                )}
              </article>
            ))}
          {data.data.pages.every((p) => !p.items.length) && <p>No matching voices.</p>}
          {data.hasNextPage && (
            <button
              type="button"
              className="btn"
              disabled={data.isFetchingNextPage}
              onClick={() => void data.fetchNextPage()}
            >
              More voices
            </button>
          )}
        </div>
      )}
      <div className="foot">
        <button className="btn" type="button" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}
