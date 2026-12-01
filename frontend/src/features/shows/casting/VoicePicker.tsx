import { useEffect, useState } from 'react';
import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { api } from '../../../lib/api';
import type { Preset, Voice } from '../../../lib/types';
import { Dialog } from '../../../components/Primitives';
import { ErrorNotice, Loading } from '../../../components/Feedback';
import { AuditionStatus, useAudition } from './useAudition';

export function VoiceButton({
  preset,
  id,
  onChange,
  paid,
}: {
  preset: Preset;
  id: string;
  onChange: (id: string) => void;
  paid: boolean;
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
          paid={paid}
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
  paid,
}: {
  preset: Preset;
  selected: string;
  onSelect: (id: string) => void;
  onClose: () => void;
  paid: boolean;
}) {
  const [search, setSearch] = useState(''),
    [query, setQuery] = useState(''),
    [sample, setSample] = useState<Voice | null>(null);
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
  const audition = useAudition(
    () => api.prepareVoice(preset.id, preset.hash, sample!.id),
    paid,
    sample?.name,
  );
  return (
    <Dialog title="Choose a voice" onClose={onClose}>
      <input
        className="input"
        aria-label="Search voices"
        placeholder="Search voices"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      <p className="small muted">
        Listen to a saved sample, or create one after confirming its cost.
      </p>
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
                    disabled={audition.pending}
                    onClick={() => {
                      setSample(v);
                      audition.prepare(() => api.prepareVoice(preset.id, preset.hash, v.id));
                    }}
                  >
                    Listen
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
                {sample?.id === v.id && (
                  <div className="voice-result">
                    {audition.pending && <Loading />}
                    <ErrorNotice error={audition.error} />
                    {audition.current?.settings.voice_id === v.id && (
                      <AuditionStatus value={audition.current} />
                    )}
                  </div>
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
      {audition.confirmation}
    </Dialog>
  );
}
