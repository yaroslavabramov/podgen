import type { ReactNode } from 'react';
import { ApiError } from '../lib/api';
const messages: Record<string, string> = {
  evaluation_run_busy: 'This preview is already being prepared.',
  worker_unavailable: 'Generation is unavailable.',
  voice_library_credentials_missing: 'The voice library is not connected.',
  voice_library_unavailable: 'Could not load voices. Try again.',
  voice_not_available: 'This voice is unavailable. Choose another voice.',
  voice_library_not_supported_for_profile: 'Only the configured voices are available.',
  paid_previews_disabled: 'Previews are disabled.',
  audition_price_unavailable: 'Could not calculate the preview price.',
  audition_confirmation_changed: 'Preview settings changed. Try again.',
  audition_failed_requires_inspection: 'This preview needs recovery.',
  cast_does_not_match_show_format: 'The number of hosts must match the show format.',
  show_catalog_limit_reached: 'Show limit reached (200).',
  connection_unavailable: 'Cannot connect to Podgen.',
  server_unavailable: 'The request failed. Try again.',
  reference_unavailable: 'This item is unavailable.',
  show_changed_reload_before_saving: 'Settings changed in another window. Reload before saving.',
  episode_changed_reload_before_action: 'The episode changed. Reload to continue.',
  episode_command_already_pending: 'This episode is already queued or running.',
  episode_writing_budget_stop_changed: 'The writing stage changed. Reload to continue.',
  episode_writing_budget_authorization_required:
    'Raise the writing budget to continue this episode.',
  run_cost_allowance_invalid: 'Enter a total above the current writing budget.',
  same_origin_action_required: 'Reload the page to continue.',
  production_preset_changed_or_unavailable: 'Update the show settings to continue.',
  paid_actions_disabled_on_this_installation: 'Generation is disabled.',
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

      {api?.fields?.map((f) => (
        <div key={f.field}>
          {f.field}: {f.message}
        </div>
      ))}
      {retry && (
        <button type="button" className="btn sm" onClick={retry}>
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
      <div>{children}</div>
    </div>
  );
}
