import { useRef } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../../lib/api';
import type { Episode } from '../../lib/types';
export function useCommand(episode: Episode, onSuccess?: () => void) {
  const client = useQueryClient(),
    ids = useRef(new Map<string, string>());
  return useMutation({
    mutationFn: ({
      operation,
      reason,
      candidates = [],
    }: {
      operation: string;
      reason: string;
      candidates?: string[];
    }) => {
      const key = JSON.stringify([episode.revision, operation, reason, candidates]);
      let id = ids.current.get(key);
      if (!id) {
        id = crypto.randomUUID();
        ids.current.set(key, id);
      }
      return api.command(episode, operation, reason, candidates, id);
    },
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['episode', episode.run_id] }),
        client.invalidateQueries({ queryKey: ['episodes'] }),
      ]);
      onSuccess?.();
    },
  });
}
