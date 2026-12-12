import { queryOptions, useQuery } from '@tanstack/react-query';
import { getLogger } from '~/lib/logger';
import { getHeroDraftOptions } from '../api';

const log = getLogger('herodraft.presets');

export const heroDraftOptionsKey = (gameType: number) =>
  ['herodraft', 'options', gameType] as const;

export function heroDraftOptionsQuery(gameType: number) {
  return queryOptions({
    queryKey: heroDraftOptionsKey(gameType),
    queryFn: async () => {
      try {
        return await getHeroDraftOptions(gameType);
      } catch (error) {
        log.warn('herodraft_options_load_failed', {
          game_type: gameType,
          error: error instanceof Error ? error.message : String(error),
        });
        throw error;
      }
    },
    staleTime: 5 * 60_000,
  });
}

export function useHeroDraftOptions(gameType: number) {
  return useQuery(heroDraftOptionsQuery(gameType));
}
