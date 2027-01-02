import { Badge } from '~/components/ui/badge';
import {
  DataTableRowActions,
  type AppColumnDef,
  type DataTableRowAction,
} from '~/components/ui/data-table';
import { formatDateTime } from '../format';
import type { SeasonMatchOut } from '../schemas';
import type { StaffAction } from './matchActionRules';

export type ReportedMatchColumnId =
  | 'match'
  | 'round'
  | 'score'
  | 'reported_by'
  | 'response'
  | 'scheduled'
  | 'actions';

export const DEFAULT_REPORTED_MATCH_COLUMNS: readonly ReportedMatchColumnId[] =
  ['match', 'round', 'score', 'reported_by', 'response', 'scheduled'];

export interface MakeReportedMatchColumnsOptions {
  testIdPrefix: string;
  columns?: readonly ReportedMatchColumnId[];
  divisionNames?: Record<number, string>;
  /** Staff actions for a row; empty hides the row's buttons. */
  actionsFor?: (match: SeasonMatchOut) => StaffAction[];
  onAction?: (action: StaffAction, match: SeasonMatchOut) => void;
}

const RESPONSE_LABELS = {
  acknowledged: 'Acknowledged',
  disputed: 'Disputed',
  none: 'Not answered',
} as const;

export function responseState(
  match: Pick<SeasonMatchOut, 'report_response'>,
): keyof typeof RESPONSE_LABELS {
  return match.report_response === 'acknowledged' ||
    match.report_response === 'disputed'
    ? match.report_response
    : 'none';
}

function wins(match: SeasonMatchOut, teamPk: number | undefined): number {
  return (match.reported_games ?? []).filter((g) => g.winner_team_id === teamPk)
    .length;
}

function reporterName(match: SeasonMatchOut): string {
  const id = match.reported_by_team_id;
  if (id === null) return '—';
  return [match.team_a, match.team_b].find((t) => t?.pk === id)?.name ?? '—';
}

/** Columns for the staff queue of reported matches. */
export function makeReportedMatchColumns({
  testIdPrefix,
  columns = DEFAULT_REPORTED_MATCH_COLUMNS,
  divisionNames = {},
  actionsFor,
  onAction,
}: MakeReportedMatchColumnsOptions): AppColumnDef<SeasonMatchOut>[] {
  const all: Record<
    ReportedMatchColumnId,
    AppColumnDef<SeasonMatchOut> | null
  > = {
    match: {
      id: 'match',
      accessorFn: (m) => `${m.team_a?.name ?? ''} ${m.team_b?.name ?? ''}`,
      enableSorting: false,
      header: 'Match',
      cell: ({ row }) => {
        const m = row.original;
        return (
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="font-medium wrap-anywhere">
              {m.team_a?.name ?? 'TBD'} vs {m.team_b?.name ?? 'TBD'}
            </span>
            <span className="text-xs text-muted-foreground md:hidden">
              {wins(m, m.team_a?.pk)}–{wins(m, m.team_b?.pk)} ·{' '}
              {RESPONSE_LABELS[responseState(m)]}
            </span>
          </div>
        );
      },
    },
    round: {
      id: 'round',
      accessorFn: (m) => m.round,
      enableSorting: false,
      header: 'Round',
      cell: ({ row }) => {
        const m = row.original;
        const label =
          m.stage === 'playoff' ? `Playoff R${m.round}` : `Week ${m.round}`;
        const division = divisionNames[m.division_id];
        return division ? `${label} · ${division}` : label;
      },
      meta: {
        headClassName: 'hidden w-32 lg:table-cell',
        cellClassName: 'hidden w-32 text-muted-foreground lg:table-cell',
      },
    },
    score: {
      id: 'score',
      enableSorting: false,
      header: 'Reported',
      cell: ({ row }) =>
        `${wins(row.original, row.original.team_a?.pk)}–${wins(row.original, row.original.team_b?.pk)}`,
      meta: {
        headClassName: 'hidden w-20 md:table-cell',
        cellClassName: 'hidden w-20 tabular-nums md:table-cell',
      },
    },
    reported_by: {
      id: 'reported_by',
      accessorFn: reporterName,
      enableSorting: false,
      header: 'Reported by',
      cell: ({ row }) => reporterName(row.original),
      meta: {
        headClassName: 'hidden w-32 lg:table-cell',
        cellClassName: 'hidden w-32 wrap-anywhere lg:table-cell',
      },
    },
    response: {
      id: 'response',
      enableSorting: false,
      header: 'Opponent',
      cell: ({ row }) => {
        const m = row.original;
        const state = responseState(m);
        return (
          <div
            className="flex min-w-0 flex-col gap-0.5"
            data-testid={`${testIdPrefix}-response-${m.pk}`}
          >
            <Badge
              variant={state === 'disputed' ? 'destructive' : 'secondary'}
              className="w-fit"
            >
              {RESPONSE_LABELS[state]}
            </Badge>
            {state === 'disputed' && m.report_dispute_reason && (
              <span className="text-xs text-muted-foreground wrap-anywhere">
                {m.report_dispute_reason}
              </span>
            )}
          </div>
        );
      },
      meta: {
        headClassName: 'hidden w-36 md:table-cell',
        cellClassName: 'hidden w-36 md:table-cell',
      },
    },
    scheduled: {
      id: 'scheduled',
      enableSorting: false,
      header: 'Played',
      cell: ({ row }) => formatDateTime(row.original.scheduled_at),
      meta: {
        headClassName: 'hidden w-40 xl:table-cell',
        cellClassName: 'hidden w-40 text-muted-foreground xl:table-cell',
      },
    },
    actions: actionsFor
      ? {
          id: 'actions',
          enableSorting: false,
          header: () => <span className="sr-only">Actions</span>,
          cell: ({ row }) => {
            const m = row.original;
            const actions: DataTableRowAction[] = actionsFor(m).map((a) => ({
              key: a.kind,
              label: a.label,
              destructive: a.destructive,
              testId: `${testIdPrefix}-${a.kind}-${m.pk}`,
              onSelect: () => onAction?.(a, m),
            }));
            return (
              <DataTableRowActions
                label={`Actions for ${m.team_a?.name ?? 'TBD'} vs ${m.team_b?.name ?? 'TBD'}`}
                actions={actions}
                inlineFrom="md"
                data-testid={`${testIdPrefix}-actions-${m.pk}`}
              />
            );
          },
          meta: {
            headClassName: 'w-16 sm:w-14 md:w-72',
            cellClassName: 'w-16 text-right sm:w-14 md:w-72',
          },
        }
      : null,
  };
  const ids =
    actionsFor && !columns.includes('actions')
      ? [...columns, 'actions' as const]
      : columns;
  return ids
    .map((id) => all[id])
    .filter((c): c is AppColumnDef<SeasonMatchOut> => c !== null);
}
