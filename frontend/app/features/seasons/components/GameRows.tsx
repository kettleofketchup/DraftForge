import { useState } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import { Input } from '~/components/ui/input';
import { Label } from '~/components/ui/label';
import { ToggleGroup, ToggleGroupItem } from '~/components/ui/toggle-group';
import { minGames, validateGames, type ResultCheck } from '../resultRules';
import type { ReportedGame, SeasonMatchOut } from '../schemas';

export interface GameRow {
  winner: number | null;
  steam: string;
}

const STEAM_ID = /^\d{1,19}$/;

/** Rows pre-filled from stored games, else the shortest possible match. */
export function initialGameRows(
  bestOf: number,
  games?: readonly { winner: number; steam: number | null }[] | null,
): GameRow[] {
  if (games && games.length > 0)
    return games.map((g) => ({
      winner: g.winner,
      steam: g.steam === null ? '' : String(g.steam),
    }));
  return Array.from({ length: minGames(bestOf) }, () => ({
    winner: null,
    steam: '',
  }));
}

export type GameRowsResult =
  | {
      ok: true;
      games: ReportedGame[];
      check: Extract<ResultCheck, { ok: true }>;
    }
  | { ok: false; error: string };

/** Client-side check with the server's rules; the server re-validates. */
export function gameRowsToRequest(
  rows: readonly GameRow[],
  match: Pick<SeasonMatchOut, 'best_of' | 'stage' | 'team_a' | 'team_b'>,
): GameRowsResult {
  if (!match.team_a || !match.team_b)
    return { ok: false, error: 'Both teams must be known.' };
  if (rows.some((r) => r.winner === null))
    return { ok: false, error: 'Pick the winner of every game.' };
  const bad = rows.find(
    (r) => r.steam !== '' && !STEAM_ID.test(r.steam.trim()),
  );
  if (bad || rows.some((r) => r.steam.trim() === '0'))
    return { ok: false, error: 'Steam match ids are positive whole numbers.' };
  const check = validateGames(
    rows.map((r) => r.winner as number),
    match.best_of,
    match.stage,
    [match.team_a.pk, match.team_b.pk],
  );
  if (!check.ok) return check;
  return {
    ok: true,
    check,
    games: rows.map((r) => ({
      winner_team_id: r.winner as number,
      steam_match_id: r.steam.trim() === '' ? null : Number(r.steam.trim()),
    })),
  };
}

interface Props {
  match: SeasonMatchOut;
  rows: GameRow[];
  onChange: (rows: GameRow[]) => void;
  testIdPrefix: string;
}

/** One row per game: a winner toggle between the two teams and an optional Steam match id. */
export function GameRows({ match, rows, onChange, testIdPrefix }: Props) {
  const [teamA, teamB] = [match.team_a, match.team_b];
  if (!teamA || !teamB) return null;
  const update = (i: number, patch: Partial<GameRow>) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="flex flex-col gap-3" data-testid={`${testIdPrefix}-games`}>
      {rows.map((row, i) => (
        <div
          key={i}
          className="flex flex-col gap-2 rounded-md border border-border/60 p-2 sm:flex-row sm:items-center"
          data-testid={`${testIdPrefix}-game-${i + 1}`}
        >
          <span className="text-sm font-medium sm:w-16">Game {i + 1}</span>
          <ToggleGroup
            type="single"
            variant="outline"
            value={row.winner === null ? '' : String(row.winner)}
            onValueChange={(v) => update(i, { winner: v ? Number(v) : null })}
            aria-label={`Winner of game ${i + 1}`}
            className="flex-wrap"
          >
            {[teamA, teamB].map((t, side) => (
              <ToggleGroupItem
                key={t.pk}
                value={String(t.pk)}
                className="max-w-40 truncate"
                data-testid={`${testIdPrefix}-game-${i + 1}-${side === 0 ? 'a' : 'b'}`}
              >
                {t.name}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <div className="flex flex-1 flex-col gap-1">
            <Label
              htmlFor={`${testIdPrefix}-steam-${i + 1}`}
              className="sr-only"
            >
              Steam match id for game {i + 1}
            </Label>
            <Input
              id={`${testIdPrefix}-steam-${i + 1}`}
              inputMode="numeric"
              placeholder="Steam match id (optional)"
              value={row.steam}
              onChange={(e) => update(i, { steam: e.target.value })}
              data-testid={`${testIdPrefix}-game-${i + 1}-steam`}
            />
          </div>
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
        {rows.length < match.best_of && (
          <SecondaryButton
            type="button"
            size="sm"
            onClick={() => onChange([...rows, { winner: null, steam: '' }])}
            data-testid={`${testIdPrefix}-add-game`}
          >
            Add game
          </SecondaryButton>
        )}
        {rows.length > 1 && (
          <SecondaryButton
            type="button"
            size="sm"
            onClick={() => onChange(rows.slice(0, -1))}
            data-testid={`${testIdPrefix}-remove-game`}
          >
            Remove last game
          </SecondaryButton>
        )}
      </div>
    </div>
  );
}

/** Local state for GameRows plus a validated request. */
export function useGameRows(
  match: SeasonMatchOut,
  initial: GameRow[] = initialGameRows(match.best_of),
) {
  const [rows, setRows] = useState<GameRow[]>(initial);
  return { rows, setRows, result: gameRowsToRequest(rows, match) };
}

export function reportedScore(
  match: Pick<SeasonMatchOut, 'team_a' | 'team_b' | 'reported_games'>,
): string {
  const games = match.reported_games ?? [];
  const a = games.filter((g) => g.winner_team_id === match.team_a?.pk).length;
  const b = games.filter((g) => g.winner_team_id === match.team_b?.pk).length;
  return `${match.team_a?.name ?? 'TBD'} ${a}–${b} ${match.team_b?.name ?? 'TBD'}`;
}
