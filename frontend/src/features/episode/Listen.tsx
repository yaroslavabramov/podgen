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
export function Listen({ episode: e, color }: { episode: Episode; color: number }) {
  const session = useSession(),
    [jump, setJump] = useState<{ seconds: number } | null>(null),
    [selected, setSelected] = useState<string[]>([]),
    [dialog, setDialog] = useState<'repair' | 'accept' | null>(null),
    [reason, setReason] = useState(''),
    [time, setTime] = useState(0);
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
  const candidates =
    findings.data?.candidates.filter(
      (f) => findings.data.matches_current_master && f.route !== 'recognition_variant',
    ) || [];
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
      />
      {media.error && <ErrorNotice error={media.error} retry={() => void media.refetch()} />}
      <div className="cols">
        <div className="stack">
          <AudioReview
            episode={e}
            findings={findings}
            selected={selected}
            setSelected={setSelected}
            onJump={setJump}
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
              <h2>Your part</h2>
              <ol className="steps">
                <li>
                  <span className="n">1</span>
                  <div>
                    <b>Listen to the recording</b>
                    <span className="small muted">Check the flagged spots in context.</span>
                  </div>
                </li>
                <li>
                  <span className="n">2</span>
                  <div>
                    <b>Repair confirmed defects</b>
                    <span className="small muted">Only selected passages are re-recorded.</span>
                  </div>
                </li>
                <li>
                  <span className="n">3</span>
                  <div>
                    <b>Accept this master</b>
                    <span className="small muted">Acceptance is final for this episode.</span>
                  </div>
                </li>
              </ol>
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
            <Unavailable>
              Paid repairs are disabled on this installation. Listening and acceptance remain
              available.
            </Unavailable>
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
              ? 'This accepts the exact master you are listening to. Further changes to this episode will be locked.'
              : 'Selected passages will be synthesized with neighbouring context and inserted into a new master. This uses paid providers.'}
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
