import type { AppColumnDef } from '~/components/ui/data-table';
import type { StandingsRowOut, Tiebreaker } from '../schemas';
import { SeasonStatusBadge } from './SeasonStatusBadge';

export type StandingsColumnId =
  | 'rank'
  | 'team'
  | 'played'
  | 'wins'
  | 'draws'
  | 'losses'
  | 'games'
  | 'diff'
  | 'points'
  | 'tiebreak';

export const DEFAULT_STANDINGS_COLUMNS: readonly StandingsColumnId[] = [
  'rank',
  'team',
  'played',
  'wins',
  'draws',
  'losses',
  'games',
  'diff',
  'points',
  'tiebreak',
];

export interface MakeStandingsColumnsOptions {
  testIdPrefix: string;
  columns?: readonly StandingsColumnId[];
  /** Draws only exist in Bo2; otherwise the D column is dropped. */
  showDraws?: boolean;
  /** The tiebreaker shown in the last column; none drops it. */
  tiebreak?: { key: Tiebreaker; label: string } | null;
}

const num = (w: string) => ({
  headClassName: `${w} text-right`,
  cellClassName: `${w} text-right tabular-nums`,
});
const numFrom = (w: string, bp: 'sm' | 'md') => ({
  headClassName: `hidden ${w} text-right ${bp}:table-cell`,
  cellClassName: `hidden ${w} text-right tabular-nums ${bp}:table-cell`,
});

function signed(n: number): string {
  return n > 0 ? `+${n}` : String(n);
}

function tiebreakText(value: number | undefined): string {
  if (value === undefined) return '—';
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

/**
 * Column defs for StandingsTable. Phones show rank, team (record stacked under
 * it) and points; the counting columns appear from `sm`/`md`.
 */
export function makeStandingsColumns({
  testIdPrefix,
  columns = DEFAULT_STANDINGS_COLUMNS,
  showDraws = false,
  tiebreak = null,
}: MakeStandingsColumnsOptions): AppColumnDef<StandingsRowOut>[] {
  const all: Record<StandingsColumnId, AppColumnDef<StandingsRowOut> | null> = {
    rank: {
      id: 'rank',
      accessorKey: 'rank',
      enableSorting: false,
      header: '#',
      cell: ({ row }) => row.original.rank,
      meta: num('w-10'),
    },
    team: {
      id: 'team',
      accessorFn: (r) => r.team.name,
      enableSorting: false,
      header: 'Team',
      cell: ({ row }) => {
        const r = row.original;
        return (
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="flex min-w-0 flex-wrap items-center gap-2">
              <span
                className={
                  r.withdrawn
                    ? 'wrap-anywhere text-muted-foreground line-through'
                    : 'wrap-anywhere'
                }
              >
                {r.team.name}
              </span>
              {r.withdrawn && (
                <SeasonStatusBadge kind="role" status="withdrawn" />
              )}
            </span>
            <span
              className="text-xs text-muted-foreground sm:hidden"
              data-testid={`${testIdPrefix}-mobile-${r.team.pk}`}
            >
              {r.wins}W{showDraws ? ` ${r.draws}D` : ''} {r.losses}L ·{' '}
              {r.game_wins}-{r.game_losses}
            </span>
          </div>
        );
      },
    },
    played: {
      id: 'played',
      accessorKey: 'played',
      enableSorting: false,
      header: 'P',
      cell: ({ row }) => row.original.played,
      meta: numFrom('w-10', 'sm'),
    },
    wins: {
      id: 'wins',
      accessorKey: 'wins',
      enableSorting: false,
      header: 'W',
      cell: ({ row }) => row.original.wins,
      meta: numFrom('w-10', 'sm'),
    },
    draws: showDraws
      ? {
          id: 'draws',
          accessorKey: 'draws',
          enableSorting: false,
          header: 'D',
          cell: ({ row }) => row.original.draws,
          meta: numFrom('w-10', 'sm'),
        }
      : null,
    losses: {
      id: 'losses',
      accessorKey: 'losses',
      enableSorting: false,
      header: 'L',
      cell: ({ row }) => row.original.losses,
      meta: numFrom('w-10', 'sm'),
    },
    games: {
      id: 'games',
      accessorFn: (r) => r.game_wins,
      enableSorting: false,
      header: 'GW-GL',
      cell: ({ row }) =>
        `${row.original.game_wins}-${row.original.game_losses}`,
      meta: numFrom('w-20', 'md'),
    },
    diff: {
      id: 'diff',
      accessorKey: 'game_diff',
      enableSorting: false,
      header: '+/-',
      cell: ({ row }) => signed(row.original.game_diff),
      meta: numFrom('w-14', 'md'),
    },
    points: {
      id: 'points',
      accessorKey: 'points',
      enableSorting: false,
      header: 'Pts',
      cell: ({ row }) => (
        <span className="font-semibold">{row.original.points}</span>
      ),
      meta: num('w-14'),
    },
    tiebreak: tiebreak
      ? {
          id: 'tiebreak',
          accessorFn: (r) => r.tiebreak[tiebreak.key] ?? 0,
          enableSorting: false,
          header: tiebreak.label,
          cell: ({ row }) => tiebreakText(row.original.tiebreak[tiebreak.key]),
          meta: numFrom('w-28', 'md'),
        }
      : null,
  };
  return columns
    .map((id) => all[id])
    .filter((c): c is AppColumnDef<StandingsRowOut> => c !== null);
}
