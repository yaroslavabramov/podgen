import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query';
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
    refetchInterval: 5000,
  });
export const useEpisode = (id: string) =>
  useQuery({ queryKey: ['episode', id], queryFn: () => api.episode(id), refetchInterval: 5000 });
