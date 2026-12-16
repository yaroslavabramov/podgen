import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { type ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useEpisode, useEpisodes, useLiveEpisodes } from './queries';

const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={client}>{children}</QueryClientProvider>
);
const tick = async (ms: number) => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
};
beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  client.clear();
  vi.useRealTimers();
});

it('polls live work and refreshes history and reviews once when a run leaves the feed', async () => {
  const reads: string[] = [];
  let running = true;
  vi.stubGlobal('fetch', async (url: string) => {
    const category = new URL(url, location.origin).searchParams.get('category')!;
    reads.push(category);
    const items = category === 'live' && running ? [{ run_id: 'editing' }] : [];
    return Response.json({ items, next_cursor: null });
  });
  renderHook(() => [useEpisodes(), useEpisodes(undefined, 'needs'), useLiveEpisodes()], {
    wrapper,
  });
  await tick(5100);
  expect(reads).toEqual(['all', 'needs', 'live', 'live']);
  running = false;
  await tick(5000);
  expect(reads.slice(4)).toEqual(['live', 'all', 'needs']);
  await tick(5000);
  expect(reads.slice(7)).toEqual(['live']);
});

it('refreshes a repair even on a finished master and stops when the worker finishes', async () => {
  const fetch = vi.fn(async () => Response.json({ status: 'assembled', active: false }));
  fetch.mockResolvedValueOnce(Response.json({ status: 'assembled', active: true }));
  vi.stubGlobal('fetch', fetch);
  const { result } = renderHook(() => useEpisode('repair'), { wrapper });
  await tick(100);
  expect(result.current.data?.active).toBe(true);
  await tick(15000);
  expect(result.current.data?.active).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(2);
});
