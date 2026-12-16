import { useEffect, useRef } from 'react';
import {
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { api } from './api';
export const useSession = () =>
  useQuery({ queryKey: ['session'], queryFn: api.session, staleTime: Infinity, retry: false });
export const useShows = () => useQuery({ queryKey: ['shows'], queryFn: api.shows });
export const useEpisodes = (show?: string, category = 'all', search = '', enabled = true) =>
  useInfiniteQuery({
    queryKey: ['episodes', show, category, search],
    enabled,
    placeholderData: keepPreviousData,
    queryFn: ({ pageParam }) => api.episodes(pageParam, show, category, search),
    initialPageParam: null as string | null,
    getNextPageParam: (p) => p.next_cursor,
    refetchInterval: category === 'live' && !search ? 5000 : false,
  });
export const useEpisode = (id: string) =>
  useQuery({
    queryKey: ['episode', id],
    queryFn: () => api.episode(id),
    refetchInterval: (query) => (query.state.data?.active ? 5000 : false),
  });

export function useLiveEpisodes(show?: string) {
  const client = useQueryClient();
  const live = useEpisodes(show, 'live');
  const previous = useRef<string | undefined>(undefined);
  const membership =
    live.data && !live.isPlaceholderData
      ? JSON.stringify([show, live.data.pages.flatMap((p) => p.items.map((e) => e.run_id))])
      : undefined;
  useEffect(() => {
    const old = previous.current;
    previous.current = membership;
    if (old === undefined || membership === undefined || old === membership) return;
    void client.invalidateQueries({
      queryKey: ['episodes', show],
      predicate: ({ queryKey }) => queryKey[2] !== 'live' || !!queryKey[3],
    });
  }, [client, show, membership]);
  return live;
}
