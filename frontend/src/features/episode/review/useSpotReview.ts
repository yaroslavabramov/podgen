import { useState } from 'react';
import type { Finding } from '../../../lib/types';
export type Verdict = 'ok' | 'defect';

/** Browser review progress belongs to one account, episode and immutable audio master.
 * It is never an authorization to repair: submission still checks the current master.
 */
export function useSpotReview(identity: string, master: string, candidates: Finding[]) {
  const [verdicts, setVerdicts] = useState<Record<string, Verdict>>(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(identity) || '{}');
      if (
        !saved ||
        typeof saved !== 'object' ||
        !('master' in saved) ||
        saved.master !== master ||
        !('verdicts' in saved) ||
        !saved.verdicts ||
        typeof saved.verdicts !== 'object'
      )
        return {};
      return Object.fromEntries(
        Object.entries(saved.verdicts).filter(
          ([id, v]) => candidates.some((f) => f.id === id) && (v === 'ok' || v === 'defect'),
        ),
      );
    } catch {
      return {};
    }
  });
  const [current, setCurrent] = useState<string | null>(
    () => candidates.find((f) => !verdicts[f.id])?.id || null,
  );
  const active = candidates.find((f) => f.id === current);
  const checked = candidates.filter((f) => verdicts[f.id]).length;
  const defects = candidates.filter((f) => verdicts[f.id] === 'defect').map((f) => f.id);
  function answer(id: string, verdict: Verdict) {
    const next = { ...verdicts, [id]: verdict };
    setVerdicts(next);
    try {
      localStorage.setItem(identity, JSON.stringify({ master, verdicts: next }));
    } catch {
      /* Review remains usable without storage. */
    }
    const index = candidates.findIndex((f) => f.id === id);
    const nextId =
      [...candidates.slice(index + 1), ...candidates.slice(0, index)].find((f) => !next[f.id])
        ?.id || null;
    setCurrent(nextId);
    return nextId;
  }
  return { active, checked, defects, verdicts, answer, setCurrent };
}
