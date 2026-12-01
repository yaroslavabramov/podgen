import type { UseQueryResult } from '@tanstack/react-query';
import type { Episode, Findings } from '../../lib/types';
import { fmt, pending } from '../../lib/format';
import { ErrorNotice, Loading, Unavailable } from '../../components/Feedback';
export function AudioReview({
  episode: e,
  findings,
  selected,
  setSelected,
  onJump,
  onRepair,
  repairEnabled,
}: {
  episode: Episode;
  findings: UseQueryResult<Findings, Error>;
  selected: string[];
  setSelected: (ids: string[]) => void;
  onJump: (jump: { seconds: number }) => void;
  onRepair: () => void;
  repairEnabled: boolean;
}) {
  const candidates =
    findings.data?.candidates.filter(
      (f) => findings.data.matches_current_master && f.route !== 'recognition_variant',
    ) || [];
  const variants =
    findings.data?.candidates.filter(
      (f) => findings.data.matches_current_master && f.route === 'recognition_variant',
    ) || [];
  return (
    <section className="card pad">
      <div className="row spread">
        <h2>{candidates.length ? 'Flagged spots' : 'Listening check'}</h2>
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
          {candidates.length ? (
            candidates.map((f) => (
              <div className="spot" key={f.id}>
                <div className="row">
                  <button
                    className="btn sm"
                    onClick={() => onJump({ seconds: Math.max(0, f.start_seconds - 3) })}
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
                ? 'No flagged passages.'
                : 'This recording includes corrections.'}
              {e.status !== 'accepted' && ' Listen before accepting the episode.'}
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
          {!!findings.data.repairs.length && (
            <details className="corrections">
              <summary>{findings.data.repairs.length} corrected passages</summary>
              {findings.data.repairs.map((r) => (
                <div className="corrected-passage" key={r.candidate_id}>
                  <p>{r.text}</p>
                  <span className="small muted">
                    {r.target_check?.heard_as_written ? '✓ Checked' : 'Listen to confirm'}
                  </span>
                </div>
              ))}
            </details>
          )}
          {selected.length > 0 && (
            <button className="btn grad" disabled={!repairEnabled || pending(e)} onClick={onRepair}>
              Re-record {selected.length} selected spots
            </button>
          )}
        </>
      )}
    </section>
  );
}
