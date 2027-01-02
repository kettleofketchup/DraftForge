import type { QueryClient, QueryKey } from '@tanstack/react-query';
import type { SeasonMatchFilters } from './schemas';

type ViewerPk = number | null;

const ROOT = 'seasons';
const MY_NOTIFICATIONS = 'my-notifications';

export const seasonKeys = {
  all: (viewerPk: ViewerPk) => [ROOT, viewerPk] as const,
  list: (viewerPk: ViewerPk, leagueId: number) =>
    [ROOT, viewerPk, 'league', leagueId] as const,
  season: (viewerPk: ViewerPk, seasonId: number) =>
    [ROOT, viewerPk, 'season', seasonId] as const,
  teams: (viewerPk: ViewerPk, seasonId: number) =>
    [...seasonKeys.season(viewerPk, seasonId), 'teams'] as const,
  matchesAll: (viewerPk: ViewerPk, seasonId: number) =>
    [...seasonKeys.season(viewerPk, seasonId), 'matches'] as const,
  matches: (
    viewerPk: ViewerPk,
    seasonId: number,
    filters: SeasonMatchFilters = {},
  ) => [...seasonKeys.matchesAll(viewerPk, seasonId), filters] as const,
  standings: (viewerPk: ViewerPk, seasonId: number) =>
    [...seasonKeys.season(viewerPk, seasonId), 'standings'] as const,
  settings: (viewerPk: ViewerPk, leagueId: number) =>
    [ROOT, viewerPk, 'settings', leagueId] as const,
  templates: (viewerPk: ViewerPk, leagueId: number) =>
    [ROOT, viewerPk, 'templates', leagueId] as const,
  notificationOptions: (viewerPk: ViewerPk, leagueId: number) =>
    [ROOT, viewerPk, 'notification-options', leagueId] as const,
  discordChannels: (viewerPk: ViewerPk, leagueId: number) =>
    [ROOT, viewerPk, 'discord-channels', leagueId] as const,
  discordRoles: (viewerPk: ViewerPk, leagueId: number) =>
    [ROOT, viewerPk, 'discord-roles', leagueId] as const,
  notifications: (viewerPk: ViewerPk, seasonId: number) =>
    [...seasonKeys.season(viewerPk, seasonId), 'notifications'] as const,
  myNotifications: (viewerPk: ViewerPk, seasonId: number) =>
    [...seasonKeys.season(viewerPk, seasonId), MY_NOTIFICATIONS] as const,
  /** Outside the season prefix, so season writes never re-run (and re-charge) lookups. */
  eligibleUsers: (viewerPk: ViewerPk, seasonId: number, term: string) =>
    [ROOT, viewerPk, 'eligible-users', seasonId, term] as const,
};

/** True for every season's `myNotifications`: one mute covers them all. */
export function isMyNotificationsKey(key: QueryKey): boolean {
  return key[0] === ROOT && key[4] === MY_NOTIFICATIONS;
}

export type SeasonInvalidationScope = 'teams' | 'matches' | 'standings';

/**
 * Keys a season write invalidates: the season (prefix of its teams, matches and
 * standings) and the league list. `scopes` narrows to the nested keys when the
 * season detail itself did not change.
 */
export function seasonInvalidationKeys(
  viewerPk: ViewerPk,
  seasonId: number,
  leagueId?: number,
  scopes?: readonly SeasonInvalidationScope[],
): QueryKey[] {
  const keys: QueryKey[] = [];
  if (!scopes) {
    keys.push(seasonKeys.season(viewerPk, seasonId));
    if (leagueId !== undefined) keys.push(seasonKeys.list(viewerPk, leagueId));
    return keys;
  }
  if (scopes.includes('teams')) keys.push(seasonKeys.teams(viewerPk, seasonId));
  if (scopes.includes('matches'))
    keys.push(seasonKeys.matchesAll(viewerPk, seasonId));
  if (scopes.includes('standings'))
    keys.push(seasonKeys.standings(viewerPk, seasonId));
  return keys;
}

export async function invalidateSeason(
  client: QueryClient,
  viewerPk: ViewerPk,
  seasonId: number,
  leagueId?: number,
  scopes?: readonly SeasonInvalidationScope[],
): Promise<void> {
  await Promise.all(
    seasonInvalidationKeys(viewerPk, seasonId, leagueId, scopes).map(
      (queryKey) => client.invalidateQueries({ queryKey }),
    ),
  );
}
