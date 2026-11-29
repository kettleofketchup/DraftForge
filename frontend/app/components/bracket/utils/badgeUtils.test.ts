import { describe, expect, it } from 'vitest';
import type { TeamType } from '~/components/tournament/types';
import type { BracketMatch } from '../types';
import { buildBadgeMapping } from './badgeUtils';
import { generateDoubleElimination } from './doubleElimination';

function buildTeams(n: number): TeamType[] {
  return Array.from({ length: n }, (_, i) => ({
    pk: i + 1,
    name: `Team ${i + 1}`,
  })) as unknown as TeamType[];
}

function winnersLetters(matches: BracketMatch[]): string[] {
  const { winners } = buildBadgeMapping(matches);
  return matches
    .filter((m) => m.bracketType === 'winners' && winners[m.id])
    .sort((a, b) => a.round - b.round || a.position - b.position)
    .map((m) => `${m.round}-${m.position}:${winners[m.id]}`);
}

function letters(n: number): string[] {
  return Array.from({ length: n }, (_, i) => String.fromCharCode(65 + i));
}

describe('buildBadgeMapping', () => {
  it.each([
    [4, 3],
    [6, 7],
    [8, 7],
    [16, 15],
  ])(
    '%i teams: letters run A.. over the %i winners games with a loser path',
    (teams, sources) => {
      const matches = generateDoubleElimination(buildTeams(teams));
      const assigned = winnersLetters(matches).map((s) => s.split(':')[1]);
      expect(assigned).toEqual(letters(sources));
    },
  );

  it('4 teams: the winners final drops its loser into the losers final as C', () => {
    const matches = generateDoubleElimination(buildTeams(4));
    expect(winnersLetters(matches)).toEqual(['1-0:A', '1-1:B', '2-0:C']);

    const wf = matches.find(
      (m) => m.bracketType === 'winners' && m.round === 2,
    )!;
    const { losers } = buildBadgeMapping(matches);
    expect(losers[`${wf.loserNextMatchId}:${wf.loserNextMatchSlot}`]).toBe('C');
  });

  it('8 teams: round 2 continues at E after the four round 1 games', () => {
    const matches = generateDoubleElimination(buildTeams(8));
    expect(winnersLetters(matches)).toEqual([
      '1-0:A',
      '1-1:B',
      '1-2:C',
      '1-3:D',
      '2-0:E',
      '2-1:F',
      '3-0:G',
    ]);
  });

  it('16 teams: the winners final is O', () => {
    const matches = generateDoubleElimination(buildTeams(16));
    expect(winnersLetters(matches).at(-1)).toBe('4-0:O');
  });

  it('every losers slot fed from the winners bracket carries its source letter', () => {
    for (const n of [4, 8, 16]) {
      const matches = generateDoubleElimination(buildTeams(n));
      const { winners, losers } = buildBadgeMapping(matches);
      for (const m of matches) {
        if (m.bracketType !== 'winners' || !m.loserNextMatchId) continue;
        expect(losers[`${m.loserNextMatchId}:${m.loserNextMatchSlot}`]).toBe(
          winners[m.id],
        );
      }
    }
  });
});
