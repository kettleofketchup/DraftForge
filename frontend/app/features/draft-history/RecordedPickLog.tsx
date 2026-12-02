import { Dices } from 'lucide-react';
import { useCallback, useId, useMemo } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import { DataTable, type AppColumnDef } from '~/components/ui/data-table';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import {
  personName,
  recordedPickLog,
  type PinnedContext,
  type RecordedPickLogRow,
} from './selection';

const nameClass = 'min-w-0 break-words [overflow-wrap:anywhere]';

function TieMark() {
  return (
    <span title="Won tie roll" className="inline-flex align-middle text-pick">
      <Dices aria-hidden className="size-4" />
      <span className="sr-only">Won tie roll</span>
    </span>
  );
}

function makeLogColumns(
  people: PinnedContext['people'],
  view: (row: RecordedPickLogRow) => void,
): AppColumnDef<RecordedPickLogRow>[] {
  return [
    {
      id: 'pick',
      header: '#',
      enableSorting: false,
      meta: { headClassName: 'w-10', cellClassName: 'w-10 tabular-nums' },
      cell: ({ row }) => row.original.pickNumber,
    },
    {
      id: 'phase',
      header: 'Phase',
      enableSorting: false,
      meta: {
        headClassName: 'hidden md:table-cell w-16',
        cellClassName: 'hidden md:table-cell w-16 tabular-nums',
      },
      cell: ({ row }) => row.original.phase,
    },
    {
      id: 'team',
      header: 'Team',
      enableSorting: false,
      meta: {
        headClassName: 'w-[36%] md:w-auto',
        cellClassName: 'w-[36%] md:w-auto',
      },
      cell: ({ row }) => (
        <span className={nameClass}>{row.original.teamName}</span>
      ),
    },
    {
      id: 'captain',
      header: 'Captain',
      enableSorting: false,
      meta: {
        headClassName: 'hidden md:table-cell',
        cellClassName: 'hidden md:table-cell',
      },
      cell: ({ row }) => (
        <span className={nameClass}>
          {personName(people, row.original.captainId)}
        </span>
      ),
    },
    {
      id: 'picked',
      header: 'Picked',
      enableSorting: false,
      cell: ({ row }) => (
        <>
          <span className={`${nameClass} font-medium`}>
            {personName(people, row.original.choiceId)}
          </span>
          {row.original.wasTie && (
            <span className="md:hidden">
              {' '}
              <TieMark />
            </span>
          )}
        </>
      ),
    },
    {
      id: 'tie',
      header: 'Tie',
      enableSorting: false,
      meta: {
        headClassName: 'hidden md:table-cell w-12',
        cellClassName: 'hidden md:table-cell w-12',
      },
      cell: ({ row }) => (row.original.wasTie ? <TieMark /> : null),
    },
    {
      id: 'action',
      header: () => <span className="sr-only">Action</span>,
      enableSorting: false,
      meta: {
        headClassName: 'w-20 md:w-28',
        cellClassName: 'w-20 md:w-28 text-right',
      },
      cell: ({ row }) =>
        row.original.checkpointId ? (
          <SecondaryButton
            size="sm"
            onClick={() => view(row.original)}
            aria-label={`View pick ${row.original.pickNumber}`}
          >
            View
          </SecondaryButton>
        ) : (
          <span className="text-xs text-muted-foreground">No snapshot</span>
        ),
    },
  ];
}

/** Every pick made by the pinned checkpoint, each linking to its own recorded checkpoint. */
export function RecordedPickLog({ context }: { context: PinnedContext }) {
  const headingId = useId();
  const tournamentId = useUserStore((s) => s.tournament?.pk ?? null);
  const draftId = useUserStore((s) => s.draft?.pk ?? null);
  const selectDraftHistory = useTournamentStore((s) => s.selectDraftHistory);
  const setAutoAdvance = useTournamentStore((s) => s.setAutoAdvance);
  const runId = context.checkpoint.run_id;

  const view = useCallback(
    (row: RecordedPickLogRow) => {
      if (tournamentId == null || draftId == null || !row.checkpointId) return;
      setAutoAdvance(false);
      selectDraftHistory({
        tournamentId,
        draftId,
        runId,
        pickNumber: row.pickNumber,
        selection: { mode: 'pinned', checkpointId: row.checkpointId },
      });
    },
    [tournamentId, draftId, runId, selectDraftHistory, setAutoAdvance],
  );

  const rows = useMemo(
    () => recordedPickLog(context.checkpoint, context.states, context.people),
    [context.checkpoint, context.states, context.people],
  );
  const columns = useMemo(
    () => makeLogColumns(context.people, view),
    [context.people, view],
  );

  return (
    <section
      aria-labelledby={headingId}
      className="flex flex-col gap-2"
      data-testid="recorded-pick-log"
    >
      <h3
        id={headingId}
        className="text-xs md:text-sm font-medium text-muted-foreground"
      >
        Picks so far
      </h3>
      <DataTable
        key={context.checkpoint.id}
        columns={columns}
        data={rows}
        getRowId={(row) => row.pickNumber}
        getRowTestId={(row) => `recorded-pick-log-row-${row.pickNumber}`}
        getRowProps={(row) =>
          row.current
            ? { 'aria-current': 'true', className: 'bg-pick-surface/30' }
            : {}
        }
        density="compact"
        pageSize={Math.max(rows.length, 1)}
        toolbarTestIdPrefix="recorded-pick-log"
        emptyMessage="No picks recorded yet."
        data-testid="recorded-pick-log-table"
      />
    </section>
  );
}
