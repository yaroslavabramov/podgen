import type {
  Editorial,
  Media,
  StoryPlan,
  Episode,
  EpisodeInput,
  EpisodePage,
  Findings,
  HistoryEvent,
  Session,
  Show,
  ShowInput,
  Sources,
} from './types';
let token = '';
export class ApiError extends Error {
  constructor(
    public code: string,
    public status: number,
    public fields?: { field: string; message: string }[],
  ) {
    super(code);
  }
}
export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', 'X-Podgen-CSRF': token, ...init.headers },
    });
  } catch {
    throw new ApiError('connection_unavailable', 0);
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(body.code || 'server_unavailable', response.status, body.fields);
  }
  return response.json();
}
const body = (value: unknown) => JSON.stringify(value);
export const api = {
  session: async () => {
    const data = await request<Session>('/session');
    token = data.csrf_token;
    return data;
  },
  shows: () => request<Show[]>('/shows'),
  saveShow: (value: ShowInput, id?: string, revision?: number, createId?: string) =>
    request<Show>(id ? `/shows/${id}` : '/shows', {
      method: id ? 'PUT' : 'POST',
      body: body({
        name: value.name,
        description: value.description,
        audience: value.audience,
        minutes: value.minutes,
        color: value.color,
        preset_id: value.preset_id,
        preset_hash: value.preset_hash,
        ...(id ? { expected_revision: revision } : { show_id: createId }),
      }),
    }),
  episodes: (cursor?: string | null, show?: string, category = 'all', search = '') => {
    const params = new URLSearchParams({ category, search });
    if (cursor) params.set('before', cursor);
    if (show) params.set('show', show);
    return request<EpisodePage>(`/episodes?${params}`);
  },
  episode: (id: string) => request<Episode>(`/episodes/${id}`),
  create: (value: EpisodeInput) =>
    request<Episode>('/episodes', { method: 'POST', body: body(value) }),
  archive: (id: string, archived: boolean) =>
    request(`/episodes/${id}/archive`, { method: 'PUT', body: body({ archived }) }),
  pause: (id: string) => request(`/episodes/${id}/pause`, { method: 'POST' }),
  command: (
    e: Episode,
    operation: string,
    reason: string,
    candidates: string[],
    commandId: string,
  ) =>
    request(`/episodes/${e.run_id}/commands`, {
      method: 'POST',
      body: body({
        command_id: commandId,
        operation,
        expected_revision: e.revision,
        reason,
        candidate_ids: candidates,
      }),
    }),
  editorial: (id: string) => request<Editorial>(`/episodes/${id}/editorial`),
  plan: (id: string) => request<StoryPlan | null>(`/episodes/${id}/plan`),
  script: (id: string) => request<Editorial['script']>(`/episodes/${id}/script`),
  media: (e: Episode) => request<Media>(`/episodes/${e.run_id}/media?revision=${e.revision}`),
  findings: (id: string) => request<Findings>(`/episodes/${id}/findings`),
  history: (id: string, before?: number) =>
    request<HistoryEvent[]>(`/episodes/${id}/history${before ? `?before=${before}` : ''}`),
  sources: (id: string) => request<Sources>(`/episodes/${id}/sources`),
};
export const audioUrl = (e: Pick<Episode, 'run_id' | 'revision'>, download = false) =>
  `/api/episodes/${e.run_id}/audio?revision=${e.revision}${download ? '&download=true' : ''}`;
export const downloadUrl = (e: Episode, kind: string) =>
  `/api/episodes/${e.run_id}/download/${kind}?revision=${e.revision}`;
