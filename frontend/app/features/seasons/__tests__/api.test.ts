import { AxiosError, type AxiosResponse } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const http = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
}));
const { get } = http;
vi.mock('~/components/api/axios', () => ({ default: http }));

import {
  createSeasonTemplate,
  deleteSeasonTemplate,
  getLeagueSeasons,
  getMySeasonNotifications,
  getSeason,
  getSeasonDiscordChannels,
  getSeasonDiscordRoles,
  getSeasonMatches,
  getSeasonNotificationOptions,
  getSeasonNotifications,
  getSeasonStandings,
  getSeasonTeams,
  getSeasonTemplates,
  saveSeasonAsTemplate,
  updateMySeasonNotifications,
  updateSeasonNotifications,
  updateSeasonTemplate,
} from '../api';
import { seasonConfigFromTemplate, toTemplateWrite } from '../schemas';
import {
  CHANNEL,
  noticeProblem,
  notificationConfig,
  notificationOptions,
  ROLE,
  seasonDetail,
  seasonList,
  seasonListItem,
  seasonMatch,
  seasonTeam,
  seasonTemplate,
  standings,
  standingsRow,
} from './fixtures';

beforeEach(() => vi.resetAllMocks());

describe('seasons api', () => {
  it('lists a league seasons', async () => {
    get.mockResolvedValue({ data: seasonList([seasonListItem()]) });
    const out = await getLeagueSeasons(3);
    expect(get).toHaveBeenCalledWith('/leagues/3/seasons/', {
      signal: undefined,
    });
    expect(out.results).toHaveLength(1);
  });

  it('gets a season', async () => {
    get.mockResolvedValue({ data: seasonDetail() });
    expect((await getSeason(7)).pk).toBe(7);
    expect(get).toHaveBeenCalledWith('/seasons/7/', { signal: undefined });
  });

  it('gets teams', async () => {
    get.mockResolvedValue({ data: [seasonTeam(1, { members: null })] });
    expect((await getSeasonTeams(7))[0].members).toBeNull();
    expect(get).toHaveBeenCalledWith('/seasons/7/teams/', {
      signal: undefined,
    });
  });

  it('gets matches with filters as params', async () => {
    get.mockResolvedValue({ data: [seasonMatch(1)] });
    await getSeasonMatches(7, { stage: 'playoff' });
    expect(get).toHaveBeenCalledWith('/seasons/7/matches/', {
      params: { stage: 'playoff' },
      signal: undefined,
    });
  });

  it('gets standings', async () => {
    get.mockResolvedValue({ data: standings([standingsRow(1)]) });
    expect((await getSeasonStandings(7)).divisions).toHaveLength(1);
  });

  it('calls the template routes and parses the rows', async () => {
    const template = seasonTemplate(4);
    const body = toTemplateWrite(
      {
        ...seasonConfigFromTemplate(template),
        name: 'Main',
        description: '',
        is_default: true,
      },
      undefined,
      null,
    );
    get.mockResolvedValue({ data: { results: [template] } });
    expect(await getSeasonTemplates(3)).toEqual([template]);
    expect(get).toHaveBeenCalledWith('/leagues/3/seasons/templates/', {
      signal: undefined,
    });

    http.post.mockResolvedValue({ data: template });
    expect((await createSeasonTemplate(3, body)).pk).toBe(4);
    expect(http.post).toHaveBeenCalledWith(
      '/leagues/3/seasons/templates/',
      body,
    );

    http.put.mockResolvedValue({ data: template });
    expect((await updateSeasonTemplate(3, 4, body)).pk).toBe(4);
    expect(http.put).toHaveBeenCalledWith(
      '/leagues/3/seasons/templates/4/',
      body,
    );

    http.delete.mockResolvedValue({ data: '' });
    await deleteSeasonTemplate(3, 4);
    expect(http.delete).toHaveBeenCalledWith('/leagues/3/seasons/templates/4/');

    const save = {
      name: 'Main',
      description: '',
      is_default: false,
      notifications_enabled: true,
    };
    expect((await saveSeasonAsTemplate(7, save)).pk).toBe(4);
    expect(http.post).toHaveBeenLastCalledWith(
      '/seasons/7/save-as-template/',
      save,
    );
  });

  it('calls the notification routes', async () => {
    const config = notificationConfig();
    const options = notificationOptions();
    get.mockResolvedValue({ data: options });
    expect(await getSeasonNotificationOptions(3)).toEqual(options);
    expect(get).toHaveBeenCalledWith(
      '/leagues/3/seasons/notification-options/',
      { signal: undefined },
    );

    const stored = { config, problems: [noticeProblem()] };
    get.mockResolvedValue({ data: stored });
    expect(await getSeasonNotifications(7)).toEqual(stored);
    expect(get).toHaveBeenLastCalledWith('/seasons/7/notifications/', {
      signal: undefined,
    });

    http.put.mockResolvedValue({ data: { config, problems: [] } });
    expect(await updateSeasonNotifications(7, config)).toEqual(config);
    expect(http.put).toHaveBeenLastCalledWith(
      '/seasons/7/notifications/',
      config,
    );
  });

  it('lists the league Discord channels and roles', async () => {
    get.mockResolvedValue({ data: { channels: [CHANNEL] } });
    expect(await getSeasonDiscordChannels(3)).toEqual([CHANNEL]);
    expect(get).toHaveBeenLastCalledWith(
      '/leagues/3/seasons/discord/channels/',
      { params: undefined },
    );
    get.mockResolvedValue({ data: { roles: [ROLE] } });
    expect(await getSeasonDiscordRoles(3, true)).toEqual([ROLE]);
    expect(get).toHaveBeenLastCalledWith('/leagues/3/seasons/discord/roles/', {
      params: { refresh: true },
    });
  });

  it('reads and writes my notifications', async () => {
    const mine = { updates_muted: true, can_mute: true, always_sent: ['A'] };
    get.mockResolvedValue({ data: mine });
    expect(await getMySeasonNotifications(7)).toEqual(mine);
    expect(get).toHaveBeenCalledWith('/seasons/7/my-notifications/', {
      signal: undefined,
    });
    http.put.mockResolvedValue({ data: mine });
    const body = { updates_muted: true };
    expect(await updateMySeasonNotifications(7, body)).toEqual(mine);
    expect(http.put).toHaveBeenLastCalledWith(
      '/seasons/7/my-notifications/',
      body,
    );
  });

  it('has no notifications of mine without an organization', async () => {
    const failed = (status: number) =>
      new AxiosError('no', undefined, undefined, undefined, {
        status,
      } as AxiosResponse);
    get.mockRejectedValue(failed(404));
    expect(await getMySeasonNotifications(7)).toBeNull();
    get.mockRejectedValue(failed(500));
    await expect(getMySeasonNotifications(7)).rejects.toThrow('no');
  });

  it.each([
    ['my notifications', () => getMySeasonNotifications(7)],
    ['notification options', () => getSeasonNotificationOptions(3)],
    ['notifications', () => getSeasonNotifications(7)],
    ['discord channels', () => getSeasonDiscordChannels(3)],
    ['discord roles', () => getSeasonDiscordRoles(3)],
    ['templates', () => getSeasonTemplates(3)],
    ['list', () => getLeagueSeasons(3)],
    ['detail', () => getSeason(7)],
    ['teams', () => getSeasonTeams(7)],
    ['matches', () => getSeasonMatches(7)],
    ['standings', () => getSeasonStandings(7)],
  ])('rejects a malformed %s body', async (_, call) => {
    get.mockResolvedValue({ data: { nope: true } });
    await expect(call()).rejects.toBeInstanceOf(ZodError);
  });
});
