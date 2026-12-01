import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api, audioUrl, downloadUrl } from '../../lib/api';
import { useSession } from '../../lib/queries';
import { dateTime, fmt, pending } from '../../lib/format';
import type { Episode } from '../../lib/types';
import { Dialog } from '../../components/Primitives';
import { ErrorNotice, Loading, Unavailable } from '../../components/Feedback';
import { AudioPlayer } from './AudioPlayer';
import { useCommand } from './useCommand';
export function Listen({ episode: e, color }: { episode: Episode; color: number }) {
  const session = useSession(),
    [jump, setJump] = useState<{ seconds: number } | null>(null),
    [selected, setSelected] = useState<string[]>([]),
    [dialog, setDialog] = useState<'repair' | 'accept' | null>(null),
    [reason, setReason] = useState('');
  const findings = useQuery({
    queryKey: ['findings', e.run_id, e.revision],
    queryFn: () => api.findings(e.run_id),
    enabled: e.verified_audio,
  });
  const editorial = useQuery({
    queryKey: ['editorial', e.run_id, e.revision],
    queryFn: () => api.editorial(e.run_id),
  });
  const command = useCommand(e, () => {
    setDialog(null);
    setSelected([]);
  });
  const candidates =
      findings.data?.candidates.filter(
        (f) => findings.data.matches_current_master && f.route !== 'recognition_variant',
      ) || [],
    variants =
      findings.data?.candidates.filter(
        (f) => findings.data.matches_current_master && f.route === 'recognition_variant',
      ) || [];
  return (
    <>
      <AudioPlayer key={e.revision} episode={e} color={color} jump={jump} />
      <div className="cols">
        <div className="stack">
          <section className="card pad">
            <div className="row spread">
              <h2>Flagged spots</h2>
              <span className="small muted">Recognition compared with the script</span>
            </div>
            {!e.verified_audio ? (
              <Unavailable>
                This older recording has no recognition audit. Playback is available; repair and
                acceptance require a verified master.
              </Unavailable>
            ) : findings.isPending ? (
              <Loading />
            ) : findings.error ? (
              <ErrorNotice error={findings.error} retry={() => void findings.refetch()} />
            ) : (
              <>
                {!findings.data.matches_current_master && (
                  <div className="note">
                    The earlier findings belong to the previous master. They are retained in the
                    archive. Listen to the replacement passages in this recording.
                  </div>
                )}
                {candidates.length ? (
                  candidates.map((f) => (
                    <div className="spot" key={f.id}>
                      <div className="row">
                        <button
                          className="btn sm"
                          onClick={() => setJump({ seconds: Math.max(0, f.start_seconds - 3) })}
                        >
                          Listen at {fmt(f.start_seconds)}
                        </button>
                        {e.status !== 'accepted' && findings.data?.can_repair && (
                          <label className="check">
                            <input
                              type="checkbox"
                              checked={selected.includes(f.id)}
                              onChange={(event) =>
                                setSelected(
                                  event.target.checked
                                    ? [...selected, f.id]
                                    : selected.filter((id) => id !== f.id),
                                )
                              }
                            />
                            Re-record this spot
                          </label>
                        )}
                      </div>
                      <div className="diff">
                        <span className="k">Script</span>
                        <span>{f.expected || 'No words here'}</span>
                        <span className="k">Recognized</span>
                        <span>{f.recognized || 'No words recognized'}</span>
                      </div>
                    </div>
                  ))
                ) : (
                  <p className="small muted">
                    {findings.data.matches_current_master
                      ? 'No discrepancies requiring your confirmation in this recognition result.'
                      : 'The unchanged audio retains its earlier verification; replaced words have local checks below.'}{' '}
                    Listen to the recording before accepting it.
                  </p>
                )}
                {variants.length > 0 && (
                  <details>
                    <summary>{variants.length} recognition spelling variants</summary>
                    {variants.map((f) => (
                      <p key={f.id}>
                        {f.expected} · {f.recognized}
                      </p>
                    ))}
                  </details>
                )}
                {findings.data?.repairs.map((r) => (
                  <div className="note" key={r.candidate_id}>
                    <b>Replaced passage</b>
                    <p>{r.text}</p>
                    <div className="small">
                      {r.target_check?.heard_as_written
                        ? 'Inserted words match the script in the local recognition check.'
                        : 'The local word check needs your attention. Listen before accepting.'}
                    </div>
                  </div>
                ))}
                {selected.length > 0 && (
                  <button
                    className="btn grad"
                    disabled={!session.data?.paid_actions || pending(e)}
                    onClick={() => {
                      setReason('These passages do not match the script.');
                      setDialog('repair');
                    }}
                  >
                    Re-record {selected.length} selected spots
                  </button>
                )}
              </>
            )}
          </section>
          <section className="card">
            <div className="tabs">
              <span className="on">Script</span>
              <span className="small muted transcript-hint">
                Time alignment is not available yet
              </span>
            </div>
            <div className="transcript">
              {editorial.isPending ? (
                <Loading />
              ) : editorial.error ? (
                <ErrorNotice error={editorial.error} />
              ) : (
                editorial.data?.script?.utterances.map((u, i) => (
                  <div className="script-line" key={u.utterance_id || i}>
                    <div className="speaker">{u.speaker}</div>
                    <p>{u.text}</p>
                  </div>
                ))
              )}
            </div>
          </section>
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
              <Unavailable>
                MP3, captions, chapters, show notes and private links are not available yet.
              </Unavailable>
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
              <Unavailable>
                Arbitrary wording, pronunciation and performance edits need a separate workflow.
              </Unavailable>
            </section>
          )}
          {!session.data?.paid_actions && e.status !== 'accepted' && (
            <Unavailable>
              Paid repairs are disabled on this installation. Listening and acceptance remain
              available.
            </Unavailable>
          )}
          <p className="small muted">
            Acceptance records your decision about this recording. A complete publication package is
            still planned. <Link to="/account?tab=capabilities">See availability</Link>.
          </p>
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
