import type { ReactNode } from 'react';
import { ApiError } from '../lib/api';
const messages: Record<string, string> = {
  show_catalog_limit_reached:
    'This local workspace supports up to 200 shows. A larger catalog is not available yet.',
  connection_unavailable: 'Cannot reach Podgen. Check the server and try again.',
  server_unavailable: 'The server could not complete this request. Your saved work is kept.',
  reference_unavailable: 'This item is unavailable or access has been withdrawn.',
  show_changed_reload_before_saving:
    'These settings changed in another window. Reload before saving.',
  episode_changed_reload_before_action: 'The episode changed. Refresh it before continuing.',
  episode_command_already_pending: 'An operation is already queued or running for this episode.',
  same_origin_action_required:
    'This session expired or the action came from another origin. Reload the page.',
  production_preset_changed_or_unavailable:
    'This production profile changed or is unavailable. Choose an available profile and save the show.',
  paid_actions_disabled_on_this_installation: 'Paid generation is disabled on this installation.',
};
export function ErrorNotice({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  const api = error instanceof ApiError ? error : null;
  return (
    <div className="note error" role="alert">
      <b>
        {api
          ? messages[api.code] || 'The operation could not be completed.'
          : 'Something went wrong.'}
      </b>
      {api && <div className="small muted">{api.code.replaceAll('_', ' ')}</div>}
      {api?.fields?.map((f) => (
        <div key={f.field}>
          {f.field}: {f.message}
        </div>
      ))}
      {retry && (
        <button className="btn sm" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
}
export function Loading({ children = 'Loading…' }: { children?: ReactNode }) {
  return (
    <div className="card pad loading" role="status">
      {children}
    </div>
  );
}
export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="card pad empty-list">
      <h2>{title}</h2>
      <div className="muted">{children}</div>
    </div>
  );
}
export function Unavailable({ children }: { children: ReactNode }) {
  return (
    <div className="note unavailable">
      <span className="label">Not available yet</span>
      <div>{children}</div>
    </div>
  );
}
