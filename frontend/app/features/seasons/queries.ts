import { useQuery } from '@tanstack/react-query';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';
import {
  getLeagueSeasons,
  getSeason,
  getSeasonMatches,
  getSeasonStandings,
  getSeasonTeams,
} from './api';
import { seasonKeys } from './queryKeys';
import type { SeasonMatchFilters } from './schemas';

const log = getLogger('Seasons');

export const SEASON_STALE_TIME = 30_000;

export function useSeasonViewerPk(): number | null {
  return useUserStore((s) => s.currentUser?.pk ?? null);
}

async function logged<T>(what: string, fn: () => Promise<T>): Promise<T> {
  try {
    return await fn();
  } catch (error) {
    log.warn(`${what} failed`, { error });
    throw error;
  }
}

export function useLeagueSeasons(leagueId: number | undefined) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.list(viewerPk, leagueId ?? 0),
    queryFn: ({ signal }) =>
      logged('league seasons', () => getLeagueSeasons(leagueId!, signal)),
    enabled: !!leagueId,
    staleTime: SEASON_STALE_TIME,
  });
}

export function useSeason(seasonId: number | undefined) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.season(viewerPk, seasonId ?? 0),
    queryFn: ({ signal }) =>
      logged('season detail', () => getSeason(seasonId!, signal)),
    enabled: !!seasonId,
    staleTime: SEASON_STALE_TIME,
  });
}

export function useSeasonTeams(seasonId: number | undefined) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.teams(viewerPk, seasonId ?? 0),
    queryFn: ({ signal }) =>
      logged('season teams', () => getSeasonTeams(seasonId!, signal)),
    enabled: !!seasonId,
    staleTime: SEASON_STALE_TIME,
  });
}

export function useSeasonMatches(
  seasonId: number | undefined,
  filters: SeasonMatchFilters = {},
) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.matches(viewerPk, seasonId ?? 0, filters),
    queryFn: ({ signal }) =>
      logged('season matches', () =>
        getSeasonMatches(seasonId!, filters, signal),
      ),
    enabled: !!seasonId,
    staleTime: SEASON_STALE_TIME,
  });
}

export function useSeasonStandings(seasonId: number | undefined) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.standings(viewerPk, seasonId ?? 0),
    queryFn: ({ signal }) =>
      logged('season standings', () => getSeasonStandings(seasonId!, signal)),
    enabled: !!seasonId,
    staleTime: SEASON_STALE_TIME,
  });
}
