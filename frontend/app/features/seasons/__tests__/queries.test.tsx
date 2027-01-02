// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import {
  getLeagueSeasons,
  getSeason,
  getSeasonDiscordChannels,
  getSeasonDiscordRoles,
  getSeasonMatches,
  getSeasonNotificationOptions,
  getSeasonNotifications,
  getSeasonStandings,
  getSeasonTeams,
  getSeasonTemplates,
} from '../api';
import {
  SEASON_STALE_TIME,
  useDiscordLoaders,
  useLeagueSeasons,
  useSeason,
  useSeasonMatches,
  useSeasonNotificationOptions,
  useSeasonNotifications,
  useSeasonStandings,
  useSeasonTeams,
  useSeasonTemplates,
} from '../queries';
import { invalidateSeason, seasonKeys } from '../queryKeys';
import {
  CHANNEL,
  notificationConfig,
  notificationOptions,
  OTHER_CHANNEL,
  ROLE,
  seasonDetail,
  seasonList,
  seasonMatch,
  seasonTeam,
  seasonTemplate,
  standings,
} from './fixtures';

vi.mock('../api', () => ({
  getLeagueSeasons: vi.fn(),
  getSeason: vi.fn(),
  getSeasonTeams: vi.fn(),
  getSeasonMatches: vi.fn(),
  getSeasonStandings: vi.fn(),
  getSeasonTemplates: vi.fn(),
  getSeasonNotificationOptions: vi.fn(),
  getSeasonNotifications: vi.fn(),
  getSeasonDiscordChannels: vi.fn(),
  getSeasonDiscordRoles: vi.fn(),
}));

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getLeagueSeasons).mockResolvedValue(seasonList([]));
  vi.mocked(getSeason).mockResolvedValue(seasonDetail());
  vi.mocked(getSeasonTeams).mockResolvedValue([seasonTeam(1)]);
  vi.mocked(getSeasonMatches).mockResolvedValue([seasonMatch(1)]);
  vi.mocked(getSeasonStandings).mockResolvedValue(standings([]));
  vi.mocked(getSeasonTemplates).mockResolvedValue([seasonTemplate(4)]);
  vi.mocked(getSeasonNotificationOptions).mockResolvedValue(
    notificationOptions(),
  );
  vi.mocked(getSeasonNotifications).mockResolvedValue({
    config: notificationConfig(),
    problems: [],
  });
  vi.mocked(getSeasonDiscordChannels).mockResolvedValue([CHANNEL]);
  vi.mocked(getSeasonDiscordRoles).mockResolvedValue([ROLE]);
  useUserStore.setState({ currentUser: { pk: 5 } as never });
});

describe('season query hooks', () => {
  it.each([
    ['list', () => useLeagueSeasons(3), seasonKeys.list(5, 3)],
    ['season', () => useSeason(7), seasonKeys.season(5, 7)],
    ['teams', () => useSeasonTeams(7), seasonKeys.teams(5, 7)],
    [
      'matches',
      () => useSeasonMatches(7, { stage: 'regular' }),
      seasonKeys.matches(5, 7, { stage: 'regular' }),
    ],
    ['templates', () => useSeasonTemplates(3), seasonKeys.templates(5, 3)],
    [
      'notification options',
      () => useSeasonNotificationOptions(3),
      seasonKeys.notificationOptions(5, 3),
    ],
    [
      'notifications',
      () => useSeasonNotifications(7),
      seasonKeys.notifications(5, 7),
    ],
    ['standings', () => useSeasonStandings(7), seasonKeys.standings(5, 7)],
  ] as [string, () => { isSuccess: boolean }, readonly unknown[]][])(
    'caches %s under its viewer key',
    async (_, hook, key) => {
      const { qc, wrapper } = setup();
      const { result } = renderHook(hook, { wrapper });
      await waitFor(() => expect(result.current.isSuccess).toBe(true));
      const query = qc.getQueryCache().find({ queryKey: key, exact: true });
      expect(query).toBeDefined();
      expect(
        (query?.options as { staleTime?: number } | undefined)?.staleTime,
      ).toBe(SEASON_STALE_TIME);
    },
  );

  it('does not fetch without an id', () => {
    const { wrapper } = setup();
    renderHook(() => useSeason(undefined), { wrapper });
    expect(getSeason).not.toHaveBeenCalled();
  });

  it('invalidateSeason covers season, list, teams, matches and standings', async () => {
    const { qc, wrapper } = setup();
    const { unmount } = renderHook(
      () => [
        useLeagueSeasons(3),
        useSeason(7),
        useSeasonTeams(7),
        useSeasonMatches(7),
        useSeasonStandings(7),
      ],
      { wrapper },
    );
    await waitFor(() =>
      expect(
        qc
          .getQueryCache()
          .getAll()
          .every((q) => q.state.status === 'success'),
      ).toBe(true),
    );
    // Inactive queries are marked stale rather than refetched, so the flag stays visible.
    unmount();
    await invalidateSeason(qc, 5, 7, 3);
    const stale = qc
      .getQueryCache()
      .getAll()
      .filter((q) => q.state.isInvalidated)
      .map((q) => q.queryKey);
    expect(stale).toEqual(
      expect.arrayContaining([
        seasonKeys.list(5, 3),
        seasonKeys.season(5, 7),
        seasonKeys.teams(5, 7),
        seasonKeys.matches(5, 7),
        seasonKeys.standings(5, 7),
      ]),
    );
  });
});

describe('useDiscordLoaders', () => {
  it('shares one request, keyed by viewer and league', async () => {
    const { qc, wrapper } = setup();
    const { result } = renderHook(() => useDiscordLoaders(3), { wrapper });
    const { loadChannels, loadRoles } = result.current;
    const lists = await Promise.all([
      loadChannels(false),
      loadChannels(false),
      loadRoles(false),
    ]);
    expect(lists).toEqual([[CHANNEL], [CHANNEL], [ROLE]]);
    await loadChannels(false);
    expect(getSeasonDiscordChannels).toHaveBeenCalledTimes(1);
    expect(getSeasonDiscordChannels).toHaveBeenCalledWith(3, false);
    expect(qc.getQueryData(seasonKeys.discordChannels(5, 3))).toEqual([
      CHANNEL,
    ]);
    expect(qc.getQueryData(seasonKeys.discordRoles(5, 3))).toEqual([ROLE]);
  });

  it('keeps its loaders until a refresh brings a new list', async () => {
    const { wrapper } = setup();
    const { result, rerender } = renderHook(() => useDiscordLoaders(3), {
      wrapper,
    });
    const first = result.current;
    await act(() => first.loadChannels(false));
    rerender();
    expect(result.current.loadChannels).toBe(first.loadChannels);

    vi.mocked(getSeasonDiscordChannels).mockResolvedValue([OTHER_CHANNEL]);
    await act(() => first.loadChannels(true));
    expect(getSeasonDiscordChannels).toHaveBeenLastCalledWith(3, true);
    expect(result.current.loadChannels).not.toBe(first.loadChannels);
    expect(result.current.loadRoles).toBe(first.loadRoles);
    expect(await result.current.loadChannels(false)).toEqual([OTHER_CHANNEL]);
    expect(getSeasonDiscordChannels).toHaveBeenCalledTimes(2);
  });
});
