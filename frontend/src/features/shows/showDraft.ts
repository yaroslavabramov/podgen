import { useSyncExternalStore } from 'react';
import type { Session, ShowInput } from '../../lib/types';

export interface ShowDraft {
  version: 1;
  id: string;
  value: ShowInput;
}
const changed = 'podgen:show-draft';
export function draftKey(session?: Pick<Session, 'project_id' | 'actor_id'>) {
  return session ? `podgen:show-draft:1:${session.project_id}:${session.actor_id}` : null;
}
function raw(key: string | null) {
  try {
    return key ? localStorage.getItem(key) : null;
  } catch {
    return null;
  }
}
export function readDraft(key: string | null): ShowDraft | null {
  try {
    const d = JSON.parse(raw(key) || 'null');
    const v = d?.value;
    const cast = v?.cast;
    if (
      d?.version !== 1 ||
      typeof d.id !== 'string' ||
      !/^[0-9a-f-]{36}$/i.test(d.id) ||
      !v ||
      !['name', 'description', 'audience', 'preset_id', 'preset_hash'].every(
        (k) => typeof v[k] === 'string',
      ) ||
      !Number.isInteger(v.minutes) ||
      !Number.isInteger(v.color) ||
      (cast &&
        (cast.version !== 'show-cast/1' ||
          typeof cast.relationship !== 'string' ||
          !Array.isArray(cast.hosts) ||
          cast.hosts.length < 1 ||
          cast.hosts.length > 2 ||
          !cast.hosts.every(
            (h: Record<string, unknown>) =>
              h &&
              ['id', 'name', 'voice_id', 'manner'].every((k) => typeof h[k] === 'string') &&
              ['teller', 'listener'].includes(String(h.role)),
          )))
    )
      return null;
    return d;
  } catch {
    return null;
  }
}
export function saveDraft(key: string, draft: ShowDraft) {
  const value = JSON.stringify(draft);
  if (raw(key) !== value) {
    localStorage.setItem(key, value);
    window.dispatchEvent(new Event(changed));
  }
}
export function clearDraft(key: string | null, id: string) {
  if (key && readDraft(key)?.id === id) {
    try {
      localStorage.removeItem(key);
      window.dispatchEvent(new Event(changed));
    } catch {
      /* The saved show is authoritative even if device cleanup fails. */
    }
  }
}
function subscribe(notify: () => void) {
  window.addEventListener('storage', notify);
  window.addEventListener(changed, notify);
  return () => {
    window.removeEventListener('storage', notify);
    window.removeEventListener(changed, notify);
  };
}
export function useShowDraft(key: string | null) {
  const value = useSyncExternalStore(
    subscribe,
    () => raw(key),
    () => null,
  );
  return value ? readDraft(key) : null;
}
