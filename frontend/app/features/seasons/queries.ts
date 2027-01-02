import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useDebouncedValue } from '~/hooks/useDebouncedValue';
import type { UserSearchStatus } from '~/hooks/useUserSearch';
import { getLogger } from '~/lib/logger';
import {
  USER_SEARCH_DEBOUNCE_MS,
  USER_SEARCH_MIN_LENGTH,
} from '~/lib/userSearch';
import { useUserStore } from '~/store/userStore';
import {
  getEligibleUsers,
  getLeagueSeasons,
  getMySeasonNotifications,
  getSeason,
  getSeasonDiscordChannels,
  getSeasonDiscordRoles,
  getSeasonMatches,
  getSeasonNotificationOptions,
  getSeasonNotifications,
  getSeasonSettings,
  getSeasonStandings,
  getSeasonTeams,
  getSeasonTemplates,
} from './api';
import { seasonKeys } from './queryKeys';
import type {
  EligibleUserOut,
  EligibleUsersOut,
  SeasonMatchFilters,
} from './schemas';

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

/** League admins only; pass undefined for anyone else. */
export function useSeasonTemplates(leagueId: number | undefined) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.templates(viewerPk, leagueId ?? 0),
    queryFn: ({ signal }) =>
      logged('season templates', () => getSeasonTemplates(leagueId!, signal)),
    enabled: !!leagueId,
    staleTime: SEASON_STALE_TIME,
  });
}

/** The message catalogue and default config. League admins only; pass undefined for anyone else. */
export function useSeasonNotificationOptions(leagueId: number | undefined) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.notificationOptions(viewerPk, leagueId ?? 0),
    queryFn: ({ signal }) =>
      logged('season notification options', () =>
        getSeasonNotificationOptions(leagueId!, signal),
      ),
    enabled: !!leagueId,
    staleTime: SEASON_STALE_TIME,
  });
}

/** League admins only. */
export function useSeasonNotifications(seasonId: number) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.notifications(viewerPk, seasonId),
    queryFn: ({ signal }) =>
      logged('season notifications', () =>
        getSeasonNotifications(seasonId, signal),
      ),
    staleTime: SEASON_STALE_TIME,
  });
}

/** A cached loader that changes, so its pickers load again, only after a refresh. */
function useListLoader<T>(
  what: string,
  queryKey: readonly unknown[],
  fetchList: (refresh: boolean) => Promise<T[]>,
): (refresh: boolean) => Promise<T[]> {
  const client = useQueryClient();
  const [refreshes, setRefreshes] = useState(0);
  return useCallback(
    async (refresh: boolean) => {
      const list = await client.fetchQuery({
        queryKey,
        queryFn: () => logged(what, () => fetchList(refresh)),
        staleTime: refresh ? 0 : SEASON_STALE_TIME,
      });
      if (refresh) setRefreshes((n) => n + 1);
      return list;
    },
    [client, what, queryKey, fetchList, refreshes],
  );
}

/** Loaders for the Discord pickers: many pickers share one request. League admins only. */
export function useDiscordLoaders(leagueId: number) {
  const viewerPk = useSeasonViewerPk();
  const loadChannels = useListLoader(
    'season discord channels',
    useMemo(
      () => seasonKeys.discordChannels(viewerPk, leagueId),
      [viewerPk, leagueId],
    ),
    useCallback(
      (refresh: boolean) => getSeasonDiscordChannels(leagueId, refresh),
      [leagueId],
    ),
  );
  const loadRoles = useListLoader(
    'season discord roles',
    useMemo(
      () => seasonKeys.discordRoles(viewerPk, leagueId),
      [viewerPk, leagueId],
    ),
    useCallback(
      (refresh: boolean) => getSeasonDiscordRoles(leagueId, refresh),
      [leagueId],
    ),
  );
  return { loadChannels, loadRoles };
}

/** The signed-in viewer's own mute; null when the league has no organization. */
export function useMySeasonNotifications(seasonId: number) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.myNotifications(viewerPk, seasonId),
    queryFn: ({ signal }) =>
      logged('my season notifications', () =>
        getMySeasonNotifications(seasonId, signal),
      ),
    enabled: viewerPk !== null,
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

/** The league's seasons toggle; admin-only, so callers gate `enabled`. */
export function useSeasonSettings(leagueId: number, enabled = true) {
  const viewerPk = useSeasonViewerPk();
  return useQuery({
    queryKey: seasonKeys.settings(viewerPk, leagueId),
    queryFn: ({ signal }) =>
      logged('season settings', () => getSeasonSettings(leagueId, signal)),
    enabled: enabled && leagueId > 0,
    staleTime: SEASON_STALE_TIME,
  });
}

export type EligibleUsersMode = EligibleUsersOut['mode'];

export interface UseEligibleUsersOptions {
  /** `exact` (private member list): look up only on `lookup()`, never per keystroke. */
  mode: EligibleUsersMode;
  /** Only when the viewer can pick members; the endpoint 403s otherwise. */
  enabled: boolean;
}

export interface EligibleUsersSearch {
  results: EligibleUserOut[];
  /** The server's mode once it has answered, else the requested one. */
  mode: EligibleUsersMode;
  status: UserSearchStatus;
  /** The term the results belong to. */
  term: string;
  /** Runs the exact lookup for the typed text (Enter or "Look up"). */
  lookup: () => void;
}

/**
 * Roster picker search (`eligible-users`). Search mode is debounced like
 * `useUserSearch`; exact mode is charged to a per-minute lookup budget, so it
 * runs only on an explicit lookup.
 */
export function useEligibleUsers(
  seasonId: number,
  q: string,
  { mode, enabled }: UseEligibleUsersOptions,
): EligibleUsersSearch {
  const viewerPk = useSeasonViewerPk();
  const typed = q.trim();
  const debounced = useDebouncedValue(typed, USER_SEARCH_DEBOUNCE_MS);
  const [submitted, setSubmitted] = useState('');

  useEffect(() => {
    if (mode === 'search') setSubmitted(debounced);
  }, [mode, debounced]);

  const term = mode === 'search' ? debounced : submitted;
  const ready = term.length >= USER_SEARCH_MIN_LENGTH;
  const query = useQuery({
    queryKey: seasonKeys.eligibleUsers(viewerPk, seasonId, term),
    queryFn: ({ signal }) =>
      logged('eligible users', () => getEligibleUsers(seasonId, term, signal)),
    enabled: enabled && ready,
    staleTime: SEASON_STALE_TIME,
    retry: false,
  });

  const lookup = useCallback(() => setSubmitted(typed), [typed]);

  let status: UserSearchStatus;
  if (typed.length < USER_SEARCH_MIN_LENGTH) status = 'too-short';
  else if (query.isFetching || (mode === 'search' && typed !== debounced))
    status = 'searching';
  else if (query.isError) status = 'error';
  else status = 'done';

  const current = ready && (mode === 'search' || term === typed);
  return {
    results: current ? (query.data?.results ?? []) : [],
    mode: query.data?.mode ?? mode,
    status,
    term,
    lookup,
  };
}
