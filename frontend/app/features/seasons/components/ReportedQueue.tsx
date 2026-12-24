import { useMemo } from 'react';
import { DataTable } from '~/components/ui/data-table';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';
import { staffActions } from './matchActionRules';
import {
  DEFAULT_REPORTED_MATCH_COLUMNS,
  makeReportedMatchColumns,
  type ReportedMatchColumnId,
} from './reportedMatchColumns';
import { useStaffMatchDialogs } from './StaffMatchDialogs';

interface Props {
  season: SeasonDetail;
  matches: SeasonMatchOut[];
  columns?: readonly ReportedMatchColumnId[];
}

const TEST_ID = 'season-reported';

/** Reported matches waiting for staff, at the top of the Schedule tab. */
export function ReportedQueue({
  season,
  matches,
  columns = DEFAULT_REPORTED_MATCH_COLUMNS,
}: Props) {
  const { open, dialogs } = useStaffMatchDialogs(season);
  const reported = useMemo(
    () => matches.filter((m) => m.status === 'reported'),
    [matches],
  );
  const divisionNames = useMemo(
    () =>
      season.divisions.length > 1
        ? Object.fromEntries(season.divisions.map((d) => [d.pk, d.name]))
        : {},
    [season.divisions],
  );
  const cols = useMemo(
    () =>
      makeReportedMatchColumns({
        testIdPrefix: TEST_ID,
        columns,
        divisionNames,
        actionsFor: (m) =>
          staffActions(m, season).filter((a) =>
            ['confirm', 'reject', 'result'].includes(a.kind),
          ),
        onAction: (a, m) => open(a.kind, m),
      }),
    [columns, divisionNames, season, open],
  );
  if (!season.viewer.can_staff) return null;
  return (
    <section className="flex flex-col gap-2" data-testid={`${TEST_ID}-queue`}>
      <h3 className="font-semibold">Reported</h3>
      <DataTable
        columns={cols}
        data={reported}
        getRowId={(m) => m.pk}
        getRowTestId={(m) => `${TEST_ID}-row-${m.pk}`}
        emptyMessage="No reports waiting for confirmation."
        data-testid={`${TEST_ID}-table`}
      />
      {dialogs}
    </section>
  );
}
