import { useMemo } from 'react';
import { DataTable } from '~/components/ui/data-table';
import { tiebreakerLabel } from '../format';
import type { SeasonDetail, StandingsRowOut } from '../schemas';
import {
  DEFAULT_STANDINGS_COLUMNS,
  makeStandingsColumns,
  type StandingsColumnId,
} from './standingsColumns';

export type { StandingsColumnId } from './standingsColumns';

export interface StandingsTableProps {
  rows: StandingsRowOut[];
  season: Pick<SeasonDetail, 'format' | 'match_best_of' | 'tiebreakers'>;
  testIdPrefix?: string;
  columns?: readonly StandingsColumnId[];
  emptyMessage?: string;
}

/** One division's standings table, with the tiebreaker order in its footer. */
export function StandingsTable({
  rows,
  season,
  testIdPrefix = 'season-standings',
  columns = DEFAULT_STANDINGS_COLUMNS,
  emptyMessage = 'No teams in this division.',
}: StandingsTableProps) {
  const first = season.tiebreakers.find((t) => t !== 'coin_flip_seed');
  const format = season.format;
  const showDraws = season.match_best_of === 2;
  const cols = useMemo(
    () =>
      makeStandingsColumns({
        testIdPrefix,
        columns,
        showDraws,
        tiebreak: first
          ? { key: first, label: tiebreakerLabel(first, format) }
          : null,
      }),
    [testIdPrefix, columns, showDraws, first, format],
  );
  const footer = [...season.tiebreakers, 'coin_flip_seed' as const]
    .filter((t, i, all) => all.indexOf(t) === i)
    .map((t) => tiebreakerLabel(t, season.format));
  return (
    <div className="flex flex-col gap-2">
      <DataTable
        columns={cols}
        data={rows}
        getRowId={(r) => r.team.pk}
        getRowTestId={(r) => `${testIdPrefix}-row-${r.team.pk}`}
        emptyMessage={emptyMessage}
        density="compact"
        data-testid={`${testIdPrefix}-table`}
      />
      <p
        className="text-xs text-muted-foreground"
        data-testid={`${testIdPrefix}-tiebreakers`}
      >
        Ties are broken by: {footer.join(' › ')}
      </p>
    </div>
  );
}
