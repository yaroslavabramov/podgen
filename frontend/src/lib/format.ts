import type { Episode } from './types';
export const fmt = (seconds: number) => {
  const n = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  return `${Math.floor(n / 60)}:${String(n % 60).padStart(2, '0')}`;
};
export const dateTime = (value: string) =>
  new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
    new Date(value),
  );
export const phaseNames: Record<string, string> = {
  research: 'Researching',
  materials: 'Reading sources',
  writing: 'Writing and checking',
  research_handoff: 'Researching a missing detail',
  terminal_materials: 'Resolving research questions',
  audio: 'Recording and checking audio',
  ready: 'Ready to listen',
};
export const pending = (e: Episode) => ['queued', 'running'].includes(e.command_status || '');
export const needsYou = (e: Episode) =>
  !e.archived &&
  (['assembled', 'needs_attention'].includes(e.status) ||
    ['failed', 'interrupted'].includes(e.command_status || ''));
export function statusOf(e: Episode): [string, string] {
  if (e.archived) return ['', 'Archived'];
  if (e.status === 'accepted') return ['ok', 'Accepted'];
  if (e.status === 'assembled') return ['accent', 'Ready to listen'];
  if (e.status === 'needs_attention' || ['failed', 'interrupted'].includes(e.command_status || ''))
    return ['warn', 'Needs attention'];
  if (e.desired_state === 'paused') return ['', e.status === 'paused' ? 'Paused' : 'Pausing'];
  if (e.status === 'prepared' && !pending(e)) return ['', 'Prepared'];
  if (pending(e) && e.command_status === 'queued') return ['info', 'Queued'];
  return ['live info', phaseNames[e.phase] || e.status];
}
