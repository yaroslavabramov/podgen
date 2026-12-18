import type {
  Audition,
  CastingSuggestions,
  Voice,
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
        cast: value.cast,
        preset_id: value.preset_id,
        preset_hash: value.preset_hash,
        ...(id ? { expected_revision: revision } : { show_id: createId }),
      }),
    }),
  casting: () => request<CastingSuggestions>('/casting'),
  voices: (preset: string, search: string, cursor?: string | null) =>
    request<{ items: Voice[]; next_cursor: string | null }>(
      `/voices?${new URLSearchParams({ preset, search, ...(cursor ? { cursor } : {}) })}`,
    ),
  voice: (preset: string, id: string) =>
    request<Voice>(`/voices/${encodeURIComponent(id)}?${new URLSearchParams({ preset })}`),
  auditions: (contextId: string, before: string | null = null) =>
    request<{ items: Audition[]; next_cursor: string | null }>(
      `/auditions?${new URLSearchParams({ context_id: contextId, ...(before ? { before } : {}) })}`,
    ),
  prepareAudition: (value: ShowInput, contextId: string) =>
    request<Audition>('/auditions/prepare', {
      method: 'POST',
      body: body({
        context_id: contextId,
        preset_id: value.preset_id,
        preset_hash: value.preset_hash,
        cast: value.cast,
        audience: value.audience,
      }),
    }),
  startAudition: (value: Audition) =>
    request<Audition>(`/auditions/${value.id}/start`, {
      method: 'POST',
      body: body({ confirmation: value.confirmation }),
    }),
  audition: (id: string) => request<Audition>(`/auditions/${id}`),
  episodes: (cursor?: string | null, show?: string, category = 'all', search = '') => {
    const params = new URLSearchParams({ category, search });
    if (cursor) params.set('before', cursor);
    if (show) params.set('show', show);
    return request<EpisodePage>(`/episodes?${params}`);
  },
  episode: (id: string) => request<Episode>(`/episodes/${id}`),
  startEpisode: (value: EpisodeInput) =>
    request<Episode>('/episodes/start', { method: 'POST', body: body(value) }),
  archive: (id: string, archived: boolean) =>
    request(`/episodes/${id}/archive`, { method: 'PUT', body: body({ archived }) }),
  pause: (id: string) => request(`/episodes/${id}/pause`, { method: 'POST' }),
  command: (
    e: Episode,
    operation: string,
    reason: string,
    candidates: string[],
    commandId: string,
    budget?: { stopId: string; maxTotalUsd: string },
    acceptShortScript = false,
  ) =>
    request(`/episodes/${e.run_id}/commands`, {
      method: 'POST',
      body: body({
        command_id: commandId,
        operation,
        expected_revision: e.revision,
        reason,
        candidate_ids: candidates,
        ...(acceptShortScript && { accept_short_script: true }),
        ...(budget && { budget_stop_id: budget.stopId, max_total_usd: budget.maxTotalUsd }),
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

export const auditionAudioUrl = (id: string) => `/api/auditions/${id}/audio`;
