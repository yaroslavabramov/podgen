import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, audioUrl, downloadUrl } from '../../lib/api';
import { useSession } from '../../lib/queries';
import { dateTime, pending } from '../../lib/format';
import type { Episode } from '../../lib/types';
import { Dialog } from '../../components/Primitives';
import { ErrorNotice, Unavailable } from '../../components/Feedback';
import { AudioPlayer } from './AudioPlayer';
import { AudioReview } from './AudioReview';
import { AudioTranscript } from './AudioTranscript';
import { useCommand } from './useCommand';
import { reviewFindings } from './review/findings';
import type { PlaybackRequest } from './review/playback';
export function Listen({ episode: e, color }: { episode: Episode; color: number }) {
  const session = useSession(),
    [jump, setJump] = useState<PlaybackRequest | null>(null),
    [selected, setSelected] = useState<string[]>([]),
    [dialog, setDialog] = useState<'repair' | 'accept' | null>(null),
    [reason, setReason] = useState(''),
    [time, setTime] = useState(0),
    [playing, setPlaying] = useState(false);
  const findings = useQuery({
    queryKey: ['findings', e.run_id, e.revision],
    queryFn: () => api.findings(e.run_id),
    enabled: e.verified_audio,
  });
  const media = useQuery({
    queryKey: ['media', e.run_id, e.revision],
    queryFn: () => api.media(e),
  });
  const command = useCommand(e, () => {
    setDialog(null);
    setSelected([]);
  });
  const review = reviewFindings(findings.data);
  const candidates =
    !review.newTakes || media.data?.audio_sha256 === review.master ? review.candidates : [];

  return (
    <>
      <AudioPlayer
        key={e.revision}
        episode={e}
        color={color}
        jump={jump}
        media={media.data}
        marks={candidates}
        onTime={setTime}
        onPlaying={setPlaying}
      />
      {media.error && <ErrorNotice error={media.error} retry={() => void media.refetch()} />}
      <div className="cols">
        <div className="stack">
          <AudioReview
            episode={e}
            findings={findings}
            media={media.data}
            identity={`podgen:spot-review:${session.data?.actor_id}:${session.data?.project_id}:${e.run_id}`}
            playback={{ seconds: time, playing }}
            setSelected={setSelected}
            onPlayback={setJump}
            repairEnabled={!!session.data?.paid_actions}
            onRepair={() => {
              setReason('These passages do not match the script.');
              setDialog('repair');
            }}
          />
          <AudioTranscript
            media={media.data}
            loading={media.isPending}
            time={time}
            onJump={setJump}
          />
        </div>
        <aside className="stack sticky">
          {e.status === 'accepted' ? (
            <section className="card pad">
              <div className="ver-pin">
                ✓ Current master accepted {e.acceptance ? dateTime(e.acceptance.accepted_at) : ''}
              </div>
              <h3>Download</h3>
              {[
                ['WAV', 'Episode audio', audioUrl(e, true)],
                ['TXT', 'Full script', downloadUrl(e, 'script')],
                ['JSON', 'Acceptance record', downloadUrl(e, 'acceptance')],
              ].map(([type, label, url]) => (
                <div className="ex" key={type}>
                  <span className="ft">{type}</span>
                  <div className="grow">
                    <b>{label}</b>
                  </div>
                  <a className="btn sm" href={url} aria-label={`Download ${label}`} download>
                    Get
                  </a>
                </div>
              ))}
            </section>
          ) : (
            <section className="card pad">
              <h2>Review recording</h2>
              <button
                className="btn grad lg full"
                disabled={pending(e) || !e.verified_audio}
                onClick={() => {
                  setReason('');
                  setDialog('accept');
                }}
              >
                Accept the episode
              </button>
            </section>
          )}
          {!session.data?.paid_actions && e.status !== 'accepted' && (
            <Unavailable>Re-recording is disabled.</Unavailable>
          )}
        </aside>
      </div>
      {dialog && (
        <Dialog
          title={
            dialog === 'accept' ? 'Accept this recording?' : `Re-record ${selected.length} spots?`
          }
          onClose={() => {
            if (!command.isPending) setDialog(null);
          }}
        >
          <p>
            {dialog === 'accept'
              ? 'Further edits will be locked.'
              : 'Re-record the selected passages? Additional charges apply.'}
          </p>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              command.mutate({
                operation: dialog,
                reason: reason.trim(),
                candidates: dialog === 'repair' ? selected : [],
              });
            }}
          >
            <label className="label" htmlFor="decision-reason">
              Reason
            </label>
            <textarea
              id="decision-reason"
              required
              maxLength={10000}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
            />
            <ErrorNotice error={command.error} />
            <div className="foot">
              <button
                className="btn"
                type="button"
                disabled={command.isPending}
                onClick={() => setDialog(null)}
              >
                Not yet
              </button>
              <button
                className="btn grad"
                type="submit"
                disabled={!reason.trim() || command.isPending}
              >
                {command.isPending
                  ? 'Submitting…'
                  : dialog === 'accept'
                    ? 'Accept recording'
                    : 'Confirm paid repair'}
              </button>
            </div>
          </form>
        </Dialog>
      )}
    </>
  );
}
