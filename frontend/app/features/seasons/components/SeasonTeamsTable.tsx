import { useMemo, useState } from 'react';
import { DataTable } from '~/components/ui/data-table';
import type { SeasonTeamOut } from '../schemas';
import { SeasonTeamRosterDialog } from './SeasonTeamRosterDialog';
import {
  DEFAULT_SEASON_TEAM_COLUMNS,
  makeSeasonTeamColumns,
  type SeasonTeamAction,
  type SeasonTeamColumnId,
} from './seasonTeamColumns';

export type { SeasonTeamAction, SeasonTeamColumnId } from './seasonTeamColumns';

export interface SeasonTeamsTableProps {
  teams: SeasonTeamOut[];
  /** Test id namespace: the table is `${prefix}-table`, rows `${prefix}-row-<id>`. */
  testIdPrefix?: string;
  columns?: readonly SeasonTeamColumnId[];
  divisionNames?: Record<number, string>;
  actions?: readonly SeasonTeamAction[];
  pending?: boolean;
  emptyMessage?: string;
}

/** The shared season team table; a row click opens the roster dialog. */
export function SeasonTeamsTable({
  teams,
  testIdPrefix = 'season-team',
  columns = DEFAULT_SEASON_TEAM_COLUMNS,
  divisionNames,
  actions,
  pending = false,
  emptyMessage = 'No teams yet.',
}: SeasonTeamsTableProps) {
  const [rosterTeam, setRosterTeam] = useState<SeasonTeamOut | null>(null);
  const showAverageMmr = teams.some((t) => t.average_mmr !== null);
  const cols = useMemo(
    () =>
      makeSeasonTeamColumns({
        testIdPrefix,
        columns,
        divisionNames,
        showAverageMmr,
        actions,
        pending,
      }),
    [testIdPrefix, columns, divisionNames, showAverageMmr, actions, pending],
  );
  return (
    <>
      <DataTable
        columns={cols}
        data={teams}
        getRowId={(t) => t.pk}
        getRowTestId={(t) => `${testIdPrefix}-row-${t.pk}`}
        onRowClick={setRosterTeam}
        emptyMessage={emptyMessage}
        data-testid={`${testIdPrefix}-table`}
      />
      <SeasonTeamRosterDialog
        team={rosterTeam}
        onOpenChange={(open) => {
          if (!open) setRosterTeam(null);
        }}
      />
    </>
  );
}
