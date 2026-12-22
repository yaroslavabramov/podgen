import { beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { ShowEditor } from '../ShowEditor';
import type { Audition, Preset, Show, ShowCast } from '../../../lib/types';

const cast: ShowCast = {
  version: 'show-cast/1',
  hosts: [
    {
      id: 'host-1',
      name: 'Pavel',
      voice_id: 'voice-a',
      role: 'teller',
      manner: 'Dry humor',
      manner_preset: 'dry',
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
  relationship: 'Old friends',
  relationship_preset: null,
};
const preset: Preset = {
  id: 'duo',
  name: 'Dialogue',
  hash: 'a'.repeat(64),
  language: 'ru',
  format: 'dialogue',
  hosts: [
    { name: 'Pavel', role: 'teller', character: 'Dry humor' },
    { name: 'Anna', role: 'listener', character: 'Quick and direct' },
  ],
  default_cast: cast,
};
let show: Show, rows: Audition[], starts: number, preparations: number;
let contexts: Map<string, Set<string>>;
const sample = (settings: Audition['settings']): Audition => ({
  id: 'sample',
  status: 'prepared',
  settings,
  settings_hash: 'b'.repeat(64),
  confirmation: 'c'.repeat(64),
  max_cost_usd: '5.50',
  created_at: '2026-12-02T00:00:00Z',
  updated_at: '2026-12-02T00:00:00Z',
  has_audio: false,
  error_code: null,
  utterances: null,
  cost: null,
});
function boot(path = '/show/show/settings') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/new-show" element={<ShowEditor />} />
          <Route path="/show/:id/settings" element={<ShowEditor />} />
          <Route path="/show/:id" element={<p>Saved show</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  localStorage.clear();
  show = {
    id: 'show',
    revision: 1,
    name: 'Decoded',
    description: '',
    audience: 'Curious adults',
    minutes: 30,
    color: 0,
    preset_id: preset.id,
    preset_hash: preset.hash,
    cast: structuredClone(cast),
  };
  rows = [];
  contexts = new Map();
  starts = 0;
  preparations = 0;
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = new URL(input, 'http://localhost');
      const path = url.pathname;
      if (path === '/api/session')
        return Response.json({
          csrf_token: 'token',
          actor_id: 'actor',
          project_id: 'project',
          paid_actions: false,
          paid_previews: true,
          presets: [
            preset,
            {
              ...preset,
              id: 'solo',
              format: 'solo',
              default_cast: {
                ...cast,
                hosts: [{ ...cast.hosts[0], manner: 'Calm', manner_preset: 'thoughtful' }],
              },
            },
            {
              ...preset,
              id: 'duo-en',
              language: 'en',
              default_cast: {
                ...cast,
                hosts: cast.hosts.map((h, i) => ({ ...h, voice_id: i === 0 ? 'Kore' : 'Aoede' })),
              },
            },
            {
              ...preset,
              id: 'solo-en',
              language: 'en',
              format: 'solo',
              default_cast: { ...cast, hosts: [{ ...cast.hosts[0], voice_id: 'Kore' }] },
            },
          ],
          deferred: [],
        });
      if (path === '/api/shows') {
        if (init?.method === 'POST') {
          const { show_id, ...value } = JSON.parse(init.body as string);
          show = { ...value, id: show_id, revision: 1 };
          return Response.json(show);
        }
        return Response.json([show]);
      }
      if (path === '/api/shows/show') {
        show = { ...show, ...JSON.parse(init!.body as string), revision: 2 };
        return Response.json(show);
      }
      if (path === '/api/casting')
        return Response.json({
          version: 'suggestions/1',
          manners: [
            { id: 'warm', name: 'Warm', description: 'Friendly and attentive.' },
            { id: 'dry', name: 'Dry', description: 'Dry humor' },
            { id: 'thoughtful', name: 'Thoughtful', description: 'Calm' },
          ],
          relationships: [
            { id: 'colleagues', name: 'Colleagues', description: 'Professional colleagues.' },
          ],
        });
      if (path === '/api/voices')
        return Response.json({
          items: [
            {
              id: 'voice-new',
              name: 'New voice',
              description: 'Warm voice',
              has_sample: true,
              sample_url: `/api/voices/voice-new/sample?preset=${url.searchParams.get('preset') || 'duo'}`,
            },
          ],
          next_cursor: null,
        });
      if (path.endsWith('/prepare')) {
        preparations++;
        const value = JSON.parse(init!.body as string);
        const a = sample(
          path.startsWith('/api/voices/')
            ? {
                kind: 'voice',
                preset_id: preset.id,
                preset_hash: preset.hash,
                voice_id: 'voice-new',
              }
            : value,
        );
        rows = [a];
        if (value.context_id) contexts.set(value.context_id, new Set([a.id]));
        return Response.json(a);
      }
      if (path.startsWith('/api/voices/'))
        return Response.json({ id: path.split('/')[3], name: path.split('/')[3], description: '' });
      if (path === '/api/auditions')
        return Response.json({
          items: rows.filter(
            (a) =>
              a.settings.kind !== 'voice' &&
              contexts.get(url.searchParams.get('context_id') || '')?.has(a.id),
          ),
          next_cursor: null,
        });
      if (path.endsWith('/start')) {
        starts++;
        rows = rows.map((a) => ({
          ...a,
          status: 'completed',
          has_audio: true,
          utterances: [{ speaker: 'Pavel', text: 'A saved conversation.' }],
        }));
        return Response.json(rows[0]);
      }
      if (path === '/api/auditions/sample') return Response.json(rows[0]);
      return Response.json({ code: 'reference_unavailable' }, { status: 404 });
    }),
  );
});
it('keeps inherited hosts when saving unrelated changes', async () => {
  show.cast = null;
  const user = userEvent.setup();
  boot();
  expect(await screen.findByDisplayValue('Quick and direct')).toBeTruthy();
  await user.type(screen.getByRole('textbox', { name: 'Name' }), ' today');
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  await screen.findByText('Saved show');
  expect(show.name).toBe('Decoded today');
  expect(show.cast).toBeNull();
});

it('persists editable casting, swaps roles and saves without buying a preview', async () => {
  const user = userEvent.setup();
  boot();
  const name = await screen.findByRole('textbox', { name: 'Host 1 name' });
  await user.clear(name);
  await user.type(name, 'Boris');
  await user.selectOptions(screen.getByRole('combobox', { name: 'Host 1 role' }), 'listener');
  expect((screen.getByRole('combobox', { name: 'Host 2 role' }) as HTMLSelectElement).value).toBe(
    'teller',
  );
  await user.selectOptions(screen.getByRole('combobox', { name: 'Host 1 manner preset' }), 'warm');
  expect(
    (screen.getByRole('textbox', { name: 'Host 1 manner' }) as HTMLTextAreaElement).value,
  ).toBe('Friendly and attentive.');
  await user.type(screen.getByRole('textbox', { name: 'Host 1 manner' }), ' Gentle humor.');
  expect(
    (screen.getByRole('combobox', { name: 'Host 1 manner preset' }) as HTMLSelectElement).value,
  ).toBe('');
  await user.selectOptions(
    screen.getByRole('combobox', { name: 'Relationship preset' }),
    'colleagues',
  );
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  expect(await screen.findByText('Saved show')).toBeTruthy();
  expect(show.cast?.hosts[0]).toMatchObject({
    id: 'host-1',
    name: 'Boris',
    role: 'listener',
    manner_preset: null,
  });
  expect(show.cast?.relationship).toBe('Professional colleagues.');
  expect(preparations).toBe(0);
  expect(starts).toBe(0);
});
it('plays a prepared voice sample immediately without admitting or charging generation', async () => {
  const user = userEvent.setup();
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  boot();
  await user.click(await screen.findByRole('button', { name: /voice-a/ }));
  await user.click(await screen.findByRole('button', { name: 'Listen' }));
  const audio = await screen.findByLabelText('New voice sample');
  expect(audio.getAttribute('src')).toBe('/api/voices/voice-new/sample?preset=duo');
  expect(audio.hasAttribute('autoplay')).toBe(true);
  expect(screen.queryByText(/Spending limit/)).toBeNull();
  expect(starts).toBe(0);
  expect(preparations).toBe(0);
  await user.click(screen.getByRole('button', { name: 'Choose' }));
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  await screen.findByText('Saved show');
  expect(show.cast?.hosts[0].voice_id).toBe('voice-new');
});
it('retains completed conversations across navigation and can restore previous settings', async () => {
  const user = userEvent.setup();
  const view = boot();
  await user.click(await screen.findByRole('button', { name: 'Try these settings' }));
  await screen.findByText('Spending limit: $5.50');
  expect(starts).toBe(0);
  await user.click(screen.getByRole('button', { name: 'Confirm and generate' }));
  await waitFor(() => expect(starts).toBe(1));
  view.unmount();
  boot();
  expect(await screen.findByText('Current settings')).toBeTruthy();
  await user.type(screen.getByRole('textbox', { name: 'Host 1 name' }), ' edited');
  expect(await screen.findByText('Previous settings')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Use these settings' }));
  expect(await screen.findByText('Current settings')).toBeTruthy();
  expect(starts).toBe(1);
});

it('retries a failed settings read without submitting the show form', async () => {
  const user = userEvent.setup();
  const originalFetch = fetch;
  let fail = true;
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string, init?: RequestInit) => {
      if (input === '/api/casting' && fail) {
        fail = false;
        return Response.json({ code: 'server_unavailable' }, { status: 503 });
      }
      return originalFetch(input, init);
    }),
  );
  boot();
  await user.click(await screen.findByRole('button', { name: 'Try again' }));
  expect(await screen.findByRole('textbox', { name: 'Host 1 name' })).toBeTruthy();
  expect(show.revision).toBe(1);
  expect(screen.queryByText('Saved show')).toBeNull();
});

it('uses the dialogue personality when adding a second host to a default solo show', async () => {
  const user = userEvent.setup();
  show.preset_id = 'solo';
  show.cast = {
    ...cast,
    hosts: [{ ...cast.hosts[0], name: 'Lee', manner: 'Calm', manner_preset: 'thoughtful' }],
  };
  boot();
  await user.click(await screen.findByRole('button', { name: 'Two hosts' }));
  expect(await screen.findByRole('textbox', { name: 'Host 1 name' })).toHaveProperty(
    'value',
    'Lee',
  );
  expect(screen.getByRole('textbox', { name: 'Host 1 manner' })).toHaveProperty(
    'value',
    'Dry humor',
  );
  await user.click(screen.getByRole('button', { name: 'One host' }));
  expect(screen.getByRole('textbox', { name: 'Host 1 manner' })).toHaveProperty('value', 'Calm');
});

it('selects language and host count independently, preserving edited hosts and choosing matching samples', async () => {
  const user = userEvent.setup();
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  boot();
  const name = await screen.findByRole('textbox', { name: 'Host 1 name' });
  await user.clear(name);
  await user.type(name, 'Boris');
  await user.type(screen.getByRole('textbox', { name: 'Host 1 manner' }), ' Keeps it precise.');
  expect(screen.queryByRole('combobox', { name: 'Production profile' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'One host' }));
  expect(screen.queryByRole('textbox', { name: 'Host 2 name' })).toBeNull();
  await user.selectOptions(screen.getByRole('combobox', { name: 'Language' }), 'en');
  expect((screen.getByRole('textbox', { name: 'Host 1 name' }) as HTMLInputElement).value).toBe(
    'Boris',
  );
  expect(
    (screen.getByRole('textbox', { name: 'Host 1 manner' }) as HTMLTextAreaElement).value,
  ).toContain('Keeps it precise.');
  await user.click(screen.getByRole('button', { name: 'Two hosts' }));
  expect(
    (await screen.findByRole('textbox', { name: 'Host 2 name' })) as HTMLInputElement,
  ).toHaveProperty('value', 'Anna');
  await user.click(await screen.findByRole('button', { name: /Kore/ }));
  await user.click(await screen.findByRole('button', { name: 'Listen' }));
  expect((await screen.findByLabelText('New voice sample')).getAttribute('src')).toBe(
    '/api/voices/voice-new/sample?preset=duo-en',
  );
  expect(starts).toBe(0);
  expect(preparations).toBe(0);
  await user.click(screen.getByRole('button', { name: 'Close' }));
  await user.click(screen.getByRole('button', { name: 'Save changes' }));
  await screen.findByText('Saved show');
  expect(show.preset_id).toBe('duo-en');
  expect(show.cast?.relationship_preset).toBeNull();
  expect(show.cast?.relationship).toBe('Old friends');
  expect(show.cast?.hosts.map((h) => h.name)).toEqual(['Boris', 'Anna']);
  expect(show.cast?.hosts.map((h) => h.voice_id)).toEqual(['Kore', 'Aoede']);
});

it('keeps a new show separate from old auditions and restores its own draft', async () => {
  const user = userEvent.setup();
  rows = [
    sample({ preset_id: preset.id, preset_hash: preset.hash, cast, audience: 'Old audience' }),
  ];
  contexts.set('old-show', new Set(['sample']));
  const view = boot('/new-show');
  await user.type(await screen.findByRole('textbox', { name: 'Name' }), 'Unfinished show');
  await screen.findByRole('button', { name: 'Try these settings' });
  await waitFor(() =>
    expect(fetch).toHaveBeenCalledWith(
      expect.stringMatching(/auditions\?context_id=/),
      expect.anything(),
    ),
  );
  expect(screen.queryByText('Previous settings')).toBeNull();
  expect(screen.queryByText('Use these settings')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Try these settings' }));
  await screen.findByText('Spending limit: $5.50');
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(await screen.findByText('Current settings')).toBeTruthy();
  expect(starts).toBe(0);
  view.unmount();
  boot('/new-show');
  await screen.findByRole('button', { name: 'Try these settings' });
  expect(await screen.findByText('Current settings')).toBeTruthy();
  expect(screen.getByRole('textbox', { name: 'Name' })).toHaveProperty('value', 'Unfinished show');
});

it('keeps the draft auditions with the saved show', async () => {
  const user = userEvent.setup();
  const view = boot('/new-show');
  await user.type(await screen.findByRole('textbox', { name: 'Name' }), 'New show');
  await user.click(screen.getByRole('button', { name: 'Try these settings' }));
  await screen.findByText('Spending limit: $5.50');
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  await screen.findByText('Current settings');
  await user.click(screen.getByRole('button', { name: 'Create show' }));
  await screen.findByText('Saved show');
  expect(contexts.get(show.id)?.has('sample')).toBe(true);
  view.unmount();
  boot(`/show/${show.id}/settings`);
  expect(await screen.findByText('Current settings')).toBeTruthy();
  expect(starts).toBe(0);
});

it('blocks paid preview admission when its draft cannot be saved', async () => {
  const save = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new Error('storage denied');
  });
  try {
    boot('/new-show');
    await screen.findByText(/Show setup could not be saved/);
    expect(screen.getByRole('button', { name: 'Try these settings' })).toHaveProperty(
      'disabled',
      true,
    );
    expect(preparations).toBe(0);
    expect(starts).toBe(0);
  } finally {
    save.mockRestore();
  }
});
