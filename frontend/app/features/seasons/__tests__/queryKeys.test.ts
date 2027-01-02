import { describe, expect, it } from 'vitest';
import { seasonInvalidationKeys, seasonKeys } from '../queryKeys';

describe('seasonKeys', () => {
  it('roots every key at seasons and the viewer', () => {
    for (const key of [
      seasonKeys.all(5),
      seasonKeys.list(5, 3),
      seasonKeys.season(5, 7),
      seasonKeys.teams(5, 7),
      seasonKeys.matches(5, 7, { stage: 'regular' }),
      seasonKeys.standings(5, 7),
    ]) {
      expect(key.slice(0, 2)).toEqual(['seasons', 5]);
    }
  });

  it('separates viewers', () => {
    expect(seasonKeys.season(5, 7)).not.toEqual(seasonKeys.season(null, 7));
  });

  it('nests teams, matches, standings and notifications under the season', () => {
    const season = seasonKeys.season(5, 7);
    expect(seasonKeys.teams(5, 7).slice(0, season.length)).toEqual(season);
    expect(seasonKeys.matches(5, 7).slice(0, season.length)).toEqual(season);
    expect(seasonKeys.standings(5, 7).slice(0, season.length)).toEqual(season);
    expect(seasonKeys.myNotifications(5, 7).slice(0, season.length)).toEqual(
      season,
    );
    expect(seasonKeys.notifications(5, 7).slice(0, season.length)).toEqual(
      season,
    );
  });

  it('keys match filters', () => {
    expect(seasonKeys.matches(5, 7, { stage: 'playoff' })).not.toEqual(
      seasonKeys.matches(5, 7, { stage: 'regular' }),
    );
  });
});

describe('seasonInvalidationKeys', () => {
  it('covers the season and the league list by default', () => {
    expect(seasonInvalidationKeys(5, 7, 3)).toEqual([
      seasonKeys.season(5, 7),
      seasonKeys.list(5, 3),
    ]);
  });

  it('narrows to teams, matches and standings', () => {
    expect(
      seasonInvalidationKeys(5, 7, 3, ['teams', 'matches', 'standings']),
    ).toEqual([
      seasonKeys.teams(5, 7),
      seasonKeys.matchesAll(5, 7),
      seasonKeys.standings(5, 7),
    ]);
  });
});
