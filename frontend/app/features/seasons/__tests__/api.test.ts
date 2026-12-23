import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get } }));

import {
  getLeagueSeasons,
  getSeason,
  getSeasonMatches,
  getSeasonStandings,
  getSeasonTeams,
} from '../api';
import {
  seasonDetail,
  seasonList,
  seasonListItem,
  seasonMatch,
  seasonTeam,
  standings,
  standingsRow,
} from './fixtures';

beforeEach(() => get.mockReset());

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

  it.each([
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
