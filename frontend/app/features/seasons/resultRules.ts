import type { SeasonMatchOut } from './schemas';

export type ResultCheck =
  | { ok: true; aWins: number; bWins: number; winner: number | null }
  | { ok: false; error: string };

/** Game wins that clinch a best-of-N (odd N), as `sweep_wins` on the server. */
export function sweepWins(bestOf: number): number {
  return Math.ceil((bestOf + 1) / 2);
}

/** Mirrors `validate_games` in backend seasons/engine/results.py. */
export function validateGames(
  games: readonly number[],
  bestOf: number,
  stage: SeasonMatchOut['stage'],
  [teamA, teamB]: readonly [number, number],
): ResultCheck {
  if (games.length === 0)
    return { ok: false, error: 'Enter at least one game.' };
  if (games.some((w) => w !== teamA && w !== teamB))
    return {
      ok: false,
      error: 'Every game winner must be one of the two teams.',
    };
  const aWins = games.filter((w) => w === teamA).length;
  const bWins = games.length - aWins;
  if (bestOf % 2 === 0) {
    if (stage === 'playoff')
      return { ok: false, error: 'Playoff matches cannot be an even best-of.' };
    if (games.length !== bestOf)
      return {
        ok: false,
        error: `A best of ${bestOf} has exactly ${bestOf} games.`,
      };
    if (aWins === bWins) return { ok: true, aWins, bWins, winner: null };
    return { ok: true, aWins, bWins, winner: aWins > bWins ? teamA : teamB };
  }
  const clinch = sweepWins(bestOf);
  let aSeen = 0;
  let bSeen = 0;
  for (let i = 0; i < games.length; i++) {
    if (games[i] === teamA) aSeen++;
    else bSeen++;
    if (Math.max(aSeen, bSeen) === clinch && i !== games.length - 1)
      return { ok: false, error: 'No game can follow the clinching game.' };
  }
  if (Math.max(aWins, bWins) !== clinch)
    return {
      ok: false,
      error: `The winner needs exactly ${clinch} game wins.`,
    };
  return { ok: true, aWins, bWins, winner: aWins === clinch ? teamA : teamB };
}

/** The fewest games a best-of-N can have: a sweep, or every game of an even best-of. */
export function minGames(bestOf: number): number {
  return bestOf % 2 === 0 ? bestOf : sweepWins(bestOf);
}
