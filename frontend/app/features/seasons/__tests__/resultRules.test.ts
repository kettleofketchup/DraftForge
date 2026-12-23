import { describe, expect, it } from 'vitest';
import { minGames, validateGames } from '../resultRules';

const A = 11;
const B = 22;
const C = 33;

function check(
  games: number[],
  bestOf: number,
  stage: 'regular' | 'playoff' = 'regular',
) {
  return validateGames(games, bestOf, stage, [A, B]);
}

function scores(
  games: number[],
  bestOf: number,
  stage: 'regular' | 'playoff' = 'regular',
) {
  const r = check(games, bestOf, stage);
  return r.ok ? [r.aWins, r.bWins, r.winner] : r.error;
}

describe('validateGames (mirrors engine/results.py)', () => {
  it('accepts Bo3 2-0 and 2-1', () => {
    expect(scores([A, A], 3)).toEqual([2, 0, A]);
    expect(scores([A, B, B], 3)).toEqual([1, 2, B]);
    expect(scores([B, A, A], 3)).toEqual([2, 1, A]);
  });

  it('refuses Bo3 games after the clinch and unfinished matches', () => {
    for (const games of [[A, A, B], [A, A, A], [A], [A, B], []]) {
      expect(check(games, 3).ok).toBe(false);
    }
  });

  it('needs exactly two games in a Bo2, which may draw', () => {
    expect(scores([A, A], 2)).toEqual([2, 0, A]);
    expect(scores([B, B], 2)).toEqual([0, 2, B]);
    expect(scores([A, B], 2)).toEqual([1, 1, null]);
    for (const games of [[A], [A, B, A], []]) {
      expect(check(games, 2).ok).toBe(false);
    }
  });

  it('handles Bo1', () => {
    expect(scores([B], 1)).toEqual([0, 1, B]);
    for (const games of [[A, B], [A, A], []]) {
      expect(check(games, 1).ok).toBe(false);
    }
  });

  it('handles a Bo5 playoff', () => {
    expect(scores([A, B, A, B, A], 5, 'playoff')).toEqual([3, 2, A]);
    expect(scores([B, B, B], 5, 'playoff')).toEqual([0, 3, B]);
    expect(check([A, A, A, B], 5, 'playoff').ok).toBe(false);
    expect(check([A, A, B, B], 5, 'playoff').ok).toBe(false);
  });

  it('refuses a winner that is not one of the teams', () => {
    expect(check([A, C], 2).ok).toBe(false);
    expect(check([C], 1).ok).toBe(false);
  });

  it('refuses playoff draws and even playoff best-ofs', () => {
    expect(check([A, B], 2, 'playoff').ok).toBe(false);
    expect(check([A, A], 2, 'playoff').ok).toBe(false);
  });

  it('knows the shortest match', () => {
    expect([1, 2, 3, 5].map(minGames)).toEqual([1, 2, 2, 3]);
  });
});
