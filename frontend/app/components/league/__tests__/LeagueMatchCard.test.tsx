// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LeagueMatchCard } from '../LeagueMatchCard';
import type { LeagueMatchType } from '../schemas';

vi.mock('~/components/bracket/modals/DotaMatchStatsModal', () => ({
  DotaMatchStatsModal: () => null,
}));

afterEach(cleanup);

function match(overrides: Partial<LeagueMatchType>): LeagueMatchType {
  return {
    pk: 1,
    tournament_pk: null,
    tournament_name: null,
    round: null,
    date_played: null,
    radiant_team: null,
    dire_team: null,
    radiant_team_name: null,
    dire_team_name: null,
    radiant_captain: null,
    dire_captain: null,
    winning_team: null,
    gameid: null,
    ...overrides,
  };
}

function winners(m: LeagueMatchType): (string | null)[] {
  const { container } = render(<LeagueMatchCard match={m} />);
  return Array.from(container.querySelectorAll('[data-winner]')).map((el) =>
    el.getAttribute('data-winner'),
  );
}

describe('LeagueMatchCard winner ring', () => {
  it('marks no side before teams are set', () => {
    expect(winners(match({}))).toEqual([]);
  });

  it('marks no side when one team is still unset', () => {
    expect(winners(match({ radiant_team: 4 }))).toEqual([]);
  });

  it('marks no side before a result is recorded', () => {
    expect(winners(match({ radiant_team: 4, dire_team: 5 }))).toEqual([]);
  });

  it('marks the radiant side when radiant won', () => {
    expect(
      winners(match({ radiant_team: 4, dire_team: 5, winning_team: 4 })),
    ).toEqual(['radiant']);
  });

  it('marks the dire side when dire won', () => {
    expect(
      winners(match({ radiant_team: 4, dire_team: 5, winning_team: 5 })),
    ).toEqual(['dire']);
  });
});
