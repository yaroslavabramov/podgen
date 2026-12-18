import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { App } from './App';
import type { Episode, Session, Show } from '../lib/types';

const profile = {
  id: 'local',
  name: 'Documentary',
  hash: 'a'.repeat(64),
  language: 'ru',
  format: 'solo' as const,
  long_episode_limits: { min_minutes: 60, max_research_jobs: 5, writing_max_cost_usd: '10.00' },
  hosts: [{ name: 'Pavel', character: 'Warm and precise', role: 'teller' }],
};
const session: Session = {
  csrf_token: 'csrf',
  actor_id: 'operator',
  project_id: 'project',
  paid_actions: true,
  presets: [profile],
  deferred: [],
};
const show: Show = {
  id: 'show',
  revision: 1,
  name: 'Decoded',
  description: 'Discoveries explained.',
  audience: 'Curious adults',
  minutes: 30,
  color: 0,
  preset_id: profile.id,
  preset_hash: profile.hash,
};
const episode: Episode = {
  active: false,
  needs_attention: false,
  run_id: 'episode',
  revision: 0,
  status: 'prepared',
  phase: 'research',
  desired_state: 'running',
  topic: 'Why did it take so long?',
  language: 'ru',
  format: 'solo',
  target_seconds: '1800',
  created_at: '2026-12-01T10:00:00Z',
  updated_at: '2026-12-01T10:00:00Z',
  error_code: null,
  acceptance: null,
  verified_audio: true,
  show_id: 'show',
  show_revision: 1,
  archived: false,
  command_id: null,
  operation: null,
  command_status: null,
  command_error: null,
};
let saved: Show[], episodes: Episode[], commands: unknown[], matchesMaster: boolean;
function boot(path = '/') {
  window.location.hash = `#${path}`;
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  matchesMaster = true;
  saved = [{ ...show }];
  episodes = [{ ...episode }];
  commands = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = new URL(input, 'http://localhost');
      const path = url.pathname,
        method = init?.method || 'GET';
      if (path === '/api/session') return Response.json(session);
      if (path === '/api/shows' && method === 'GET') return Response.json(saved);
      if (path === '/api/shows' && method === 'POST') {
        const s = { ...JSON.parse(init!.body as string), id: 'new-show', revision: 1 };
        saved.push(s);
        return Response.json(s, { status: 201 });
      }
      if (path === '/api/shows/show' && method === 'PUT') {
        const submitted = JSON.parse(init!.body as string);
        if ('id' in submitted || 'revision' in submitted)
          return Response.json({ code: 'validation_error' }, { status: 422 });
        saved = [{ ...JSON.parse(init!.body as string), id: 'show', revision: 2 }];
        return Response.json(saved[0]);
      }
      if (path === '/api/episodes' && method === 'GET') {
        const category = url.searchParams.get('category');
        return Response.json({
          items: category === 'needs' || category === 'live' ? [] : episodes,
          next_cursor: null,
        });
      }
      if (path === '/api/episodes/start' && method === 'POST') {
        commands.push({ operation: 'run', ...JSON.parse(init!.body as string) });
        const b = JSON.parse(init!.body as string);
        const e = {
          ...episode,
          run_id: b.run_id,
          topic: b.topic,
          active: true,
          command_status: 'queued',
        };
        episodes.push(e);
        return Response.json(e, { status: 201 });
      }
      if (path.endsWith('/commands')) {
        commands.push(JSON.parse(init!.body as string));
        episodes = episodes.map((e) => ({ ...e, command_status: 'queued' }));
        return Response.json({ status: 'queued' }, { status: 202 });
      }
      if (path.endsWith('/findings'))
        return Response.json({
          candidates: [
            {
              id: 'finding',
              route: 'user_confirmation',
              expected: 'chronology',
              recognized: 'chronologies',
              start_seconds: 1,
              end_seconds: 2,
            },
          ],
          can_repair: true,
          matches_current_master: matchesMaster,
          repairs: [],
        });
      if (path.endsWith('/media'))
        return Response.json({
          audio_sha256: 'a'.repeat(64),
          duration: 120,
          peaks: [0.2, 0.8, 0.4],
          utterances: [{ speaker: 'Pavel', text: 'The verified script.', start_seconds: 0 }],
        });
      if (path.endsWith('/script'))
        return Response.json({ utterances: [{ speaker: 'Pavel', text: 'The verified script.' }] });
      if (path.endsWith('/plan')) return Response.json(null);
      if (
        path.startsWith('/api/episodes/') &&
        !path.endsWith('/editorial') &&
        !path.endsWith('/findings')
      )
        return Response.json(episodes.find((e) => e.run_id === path.split('/')[3]) || episode);
      return Response.json({ code: 'reference_unavailable' }, { status: 404 });
    }),
  );
});
describe('Product flows', () => {
  it('starts a prepared episode directly from the library', async () => {
    const user = userEvent.setup();
    boot();
    await user.click(await screen.findByText(episode.topic));
    await user.click(await screen.findByRole('button', { name: 'Generate episode' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    await waitFor(() => expect(commands).toHaveLength(1));
    expect(commands[0]).toMatchObject({
      operation: 'run',
      expected_revision: 0,
      candidate_ids: [],
    });
    expect(await screen.findByRole('heading', { name: 'Queued for production' })).toBeTruthy();
  });
  it('persists show changes through the API and shows saved data after navigation', async () => {
    const user = userEvent.setup();
    boot('/show/show/settings');
    const name = await screen.findByRole('textbox', { name: 'Name' });
    await user.clear(name);
    await user.type(name, 'New title');
    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(await screen.findByRole('heading', { name: 'New title' })).toBeTruthy();
    expect(saved[0]).toMatchObject({ name: 'New title', revision: 2, expected_revision: 1 });
  });
  it('starts production directly from the episode question', async () => {
    const user = userEvent.setup();
    boot('/new?show=show');
    const question = await screen.findByRole('textbox', { name: 'Episode question' });
    await user.type(question, 'Why does GPS need relativity?');
    await user.click(screen.getByRole('button', { name: 'Generate episode' }));
    expect(
      await screen.findByRole('heading', { name: 'Why does GPS need relativity?' }),
    ).toBeTruthy();
    expect(commands).toHaveLength(1);
    expect(commands[0]).not.toHaveProperty('max_research_jobs');
    expect(commands[0]).not.toHaveProperty('writing_max_cost_usd');
    expect(screen.queryByRole('dialog')).toBeNull();
  });
  it.each(['10.00', '8'])('offers installed long episode limits and sends $%s', async (amount) => {
    const user = userEvent.setup();
    boot('/new?show=show&minutes=60');
    const budget = await screen.findByPlaceholderText('10.00');
    expect(screen.getByText(/5 jobs maximum/)).toBeTruthy();
    if (amount !== '10.00') await user.type(budget, amount);
    await user.type(screen.getByRole('textbox', { name: 'Episode question' }), 'Long story?');
    await user.click(screen.getByRole('button', { name: 'Generate episode' }));
    await waitFor(() => expect(commands).toHaveLength(1));
    expect(commands[0]).toMatchObject({
      minutes: 60,
      writing_max_cost_usd: amount,
      max_research_jobs: 5,
    });
  });
  it('requires a separate recording decision for the exact short script', async () => {
    episodes = [
      {
        ...episode,
        revision: 12,
        phase: 'audio',
        status: 'needs_attention',
        command_status: 'succeeded',
        error_code: 'episode_short_script_confirmation_required',
        shortfall: { current_words: 2610, minimum_words: 3924, target_words: 4360 },
      },
    ];
    const user = userEvent.setup();
    boot('/e/episode');
    await user.click(await screen.findByRole('button', { name: 'Record this shorter script' }));
    expect(screen.queryByRole('button', { name: 'Continue saved work' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Not yet' }));
    expect(commands).toHaveLength(0);
    await user.click(screen.getByRole('button', { name: 'Record this shorter script' }));
    await user.click(screen.getByRole('button', { name: 'Confirm paid recording' }));
    await waitFor(() => expect(commands).toHaveLength(1));
    expect(commands[0]).toMatchObject({
      operation: 'resume',
      expected_revision: 12,
      accept_short_script: true,
    });
  });
  it('continues stopped writing only after the user authorizes a higher total', async () => {
    episodes = [
      {
        ...episode,
        revision: 7,
        phase: 'writing',
        status: 'needs_attention',
        command_status: 'failed',
        budget_stop: {
          stop_id: 'refusal',
          stage: 'plan-review-revised',
          recorded_microusd: 1_200_000,
          limit_microusd: 5_000_000,
          stage_limit_microusd: 1_500_000,
        },
      },
    ];
    const user = userEvent.setup();
    boot('/e/episode');
    expect(await screen.findByRole('heading', { name: 'Writing budget reached' })).toBeTruthy();
    for (const text of ['Revised plan review', '$1.20', '$1.50', '$5.00']) {
      expect(screen.getByText(text)).toBeTruthy();
    }
    expect(screen.queryByRole('button', { name: 'Continue saved work' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Raise budget and continue' }));
    const input = screen.getByRole('textbox', { name: 'New total writing budget (USD)' });
    const authorize = screen.getByRole('button', {
      name: 'Authorize and continue',
    }) as HTMLButtonElement;
    expect(authorize.disabled).toBe(true);
    await user.type(input, '5.00');
    expect(authorize.disabled).toBe(true);
    expect(commands).toHaveLength(0);
    await user.clear(input);
    await user.type(input, '7.25');
    await user.click(authorize);
    await waitFor(() => expect(commands).toHaveLength(1));
    expect(commands[0]).toMatchObject({
      operation: 'continue_budget',
      expected_revision: 7,
      max_total_usd: '7.25',
      budget_stop_id: 'refusal',
    });
  });
  it('keeps an unsent brief after remounting', async () => {
    const user = userEvent.setup();
    const view = boot('/new');
    await user.type(
      await screen.findByRole('textbox', { name: 'Episode question' }),
      'A saved question',
    );
    view.unmount();
    boot('/new');
    expect(
      ((await screen.findByRole('textbox', { name: 'Episode question' })) as HTMLTextAreaElement)
        .value,
    ).toBe('A saved question');
  });
  it('shows an actionable connection error instead of demo success', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));
    boot();
    expect((await screen.findByRole('alert')).textContent).toContain('Cannot connect to Podgen');
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy();
  });
  it('offers show creation when the library is empty', async () => {
    saved = [];
    episodes = [];
    boot();
    expect(
      await screen.findByRole('heading', { name: 'Your first show starts here' }),
    ).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Create a show' })).toBeTruthy();
  });
  it('submits only selected confirmed audio findings after explicit confirmation', async () => {
    episodes = [{ ...episode, status: 'assembled' }];
    const user = userEvent.setup();
    boot('/e/episode?tab=listen');
    await user.click(await screen.findByRole('button', { name: /No, re-record it/ }));
    await user.click(screen.getByRole('button', { name: 'Re-record 1 spot' }));
    expect(commands).toHaveLength(0);
    await user.click(screen.getByRole('button', { name: 'Confirm paid repair' }));
    await waitFor(() => expect(commands).toHaveLength(1));
    expect(commands[0]).toMatchObject({
      operation: 'repair',
      candidate_ids: ['finding'],
      expected_revision: 0,
    });
  });
  it('never seeks the current recording using findings from an earlier master', async () => {
    episodes = [{ ...episode, status: 'assembled' }];
    matchesMaster = false;
    boot('/e/episode?tab=listen');
    expect(await screen.findByText(/This recording includes corrections/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Play fragment' })).toBeNull();
    expect(screen.queryByRole('button', { name: /No, re-record it/ })).toBeNull();
  });
});

it('chooses a storyteller for this episode without editing the show', async () => {
  const user = userEvent.setup();
  saved[0].cast = {
    version: 'show-cast/1',
    relationship: 'Friends',
    relationship_preset: null,
    hosts: [
      {
        id: 'host-1',
        name: 'Pavel',
        voice_id: 'voice-a',
        role: 'teller',
        manner: 'Precise',
        manner_preset: null,
      },
      {
        id: 'host-2',
        name: 'Anna',
        voice_id: 'voice-b',
        role: 'listener',
        manner: 'Curious',
        manner_preset: null,
      },
    ],
  };
  boot('/new?show=show');
  await user.click(await screen.findByRole('radio', { name: 'Anna tells the story' }));
  expect(
    screen.getByRole('radio', { name: 'Anna tells the story' }).getAttribute('aria-checked'),
  ).toBe('true');
  await user.type(screen.getByRole('textbox', { name: 'Episode question' }), 'What happened?');
  await user.click(screen.getByRole('button', { name: 'Generate episode' }));
  await waitFor(() => expect(commands).toHaveLength(1));
  expect(commands[0]).toMatchObject({ storyteller_id: 'host-2', operation: 'run' });
  expect(saved[0].cast.hosts[0].role).toBe('teller');
  expect(saved[0].cast.hosts[1].voice_id).toBe('voice-b');
  expect(screen.queryByRole('dialog')).toBeNull();
});
