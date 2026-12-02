import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, auditionAudioUrl } from '../../../lib/api';
import type { Audition } from '../../../lib/types';
import { Dialog } from '../../../components/Primitives';
import { ErrorNotice } from '../../../components/Feedback';

export function useAudition(prepare: () => Promise<Audition>, paid: boolean, label?: string) {
  const client = useQueryClient();
  const [quote, setQuote] = useState<Audition | null>(null);
  const [active, setActive] = useState<Audition | null>(null);
  const preparation = useMutation({
    mutationFn: (request: () => Promise<Audition>) => request(),
    onSuccess: (value) => {
      if (value.status === 'prepared' || value.status === 'interrupted') setQuote(value);
      else setActive(value);
      void client.invalidateQueries({ queryKey: ['auditions'] });
    },
  });
  const start = useMutation({
    mutationFn: () => api.startAudition(quote!),
    onSuccess: (value) => {
      setQuote(null);
      setActive(value);
      void client.invalidateQueries({ queryKey: ['auditions'] });
    },
  });
  const status = useQuery({
    queryKey: ['audition', active?.id],
    queryFn: () => api.audition(active!.id),
    enabled: !!active,
    initialData: active || undefined,
    refetchInterval: (query) =>
      ['queued', 'running'].includes(query.state.data?.status || '') ? 1500 : false,
  });
  const current = status.data || active;
  return {
    run: () => preparation.mutate(prepare),
    prepare: (request: () => Promise<Audition>) => preparation.mutate(request),
    resume: (value: Audition) => setQuote(value),
    pending: preparation.isPending,
    current,
    error: preparation.error,
    confirmation: quote && (
      <Dialog
        title={quote.settings.kind === 'voice' ? 'Preview this voice?' : 'Try these hosts?'}
        onClose={() => {
          if (!start.isPending) setQuote(null);
        }}
      >
        <p>
          {quote.settings.kind === 'voice'
            ? 'Create a short sample of this voice.'
            : 'Record a short fictional conversation using the selected voices, characters and relationship.'}
        </p>
        {quote.settings.cast && (
          <p>
            {quote.settings.cast.hosts.map((h) => h.name).join(' & ')} ·{' '}
            {quote.settings.cast.relationship}
          </p>
        )}
        {quote.settings.voice_id && <p>{label || quote.settings.voice_id}</p>}
        <p>
          <b>Spending limit: ${quote.max_cost_usd}</b>
        </p>
        <p className="small muted">
          Completed samples are saved. Playing them again is free. The actual usage estimate appears
          with the result.
        </p>
        {!paid && <p className="note">Audition generation is disabled on this installation.</p>}
        <ErrorNotice error={start.error} />
        <div className="foot">
          <button
            type="button"
            className="btn"
            disabled={start.isPending}
            onClick={() => setQuote(null)}
          >
            Cancel
          </button>
          <button
            type="button"
            className="btn grad"
            disabled={!paid || start.isPending}
            onClick={() => start.mutate()}
          >
            {start.isPending ? 'Starting…' : 'Confirm and generate'}
          </button>
        </div>
      </Dialog>
    ),
  };
}
export function AuditionStatus({ value }: { value: Audition }) {
  if (value.status === 'prepared')
    return <p className="small muted">Ready to record · Spending limit: ${value.max_cost_usd}</p>;
  if (value.status === 'queued' || value.status === 'running')
    return (
      <p role="status" className="small muted">
        {value.status === 'queued'
          ? 'Waiting to start…'
          : value.phase === 'writing'
            ? 'Writing the conversation…'
            : value.phase === 'recording'
              ? 'Recording the voices…'
              : 'Preparing the preview…'}{' '}
        · You can leave this page and return later.
      </p>
    );
  if (value.status === 'interrupted')
    return (
      <p className="note">
        The audition was interrupted. Continue the saved audition to recover completed work.
      </p>
    );
  if (value.status === 'failed')
    return (
      <p className="note error" role="alert">
        {['run_elapsed_budget_exceeded', 'audition_time_limit_exceeded'].includes(
          value.error_code || '',
        )
          ? 'The preview exceeded its time limit. It has not been restarted.'
          : 'The preview could not finish. Completed work is kept, and generation is not repeated automatically.'}
      </p>
    );
  if (value.status === 'completed' && value.has_audio)
    return (
      <audio
        controls
        preload="metadata"
        src={auditionAudioUrl(value.id)}
        className="audition-audio"
      />
    );
  return null;
}
