import { useId, useMemo } from 'react';
import { Badge } from '~/components/ui/badge';
import { DataTable, type AppColumnDef } from '~/components/ui/data-table';
import { Skeleton } from '~/components/ui/skeleton';
import { UserAvatar } from '~/components/user/UserAvatar';
import {
  personRef,
  recordedPool,
  type PinnedContext,
  type RecordedPoolRow,
} from './selection';

export const LEAGUE_RATING_SOURCE =
  "Ratings from the draft league's ranking at this pick.";
export const NO_LEAGUE_RATING_SOURCE =
  'This draft has no league, so no league ranking was recorded (N/A).';

function poolHeading(context: PinnedContext, recorded: boolean): string {
  const { kind, pick_number: pick } = context.checkpoint;
  const base =
    kind === 'pick_committed' && pick != null
      ? `Available players before pick ${pick}`
      : 'Available players at this checkpoint';
  return recorded ? `${base} (recorded)` : base;
}

function makePoolColumns(
  people: PinnedContext['people'],
): AppColumnDef<RecordedPoolRow>[] {
  return [
    {
      id: 'player',
      header: 'Player',
      enableSorting: false,
      cell: ({ row }) => (
        <div className="flex min-w-0 items-center gap-2">
          <UserAvatar
            user={personRef(people, row.original.userId) ?? undefined}
            fallbackName={row.original.name}
            size="sm"
          />
          <span className="min-w-0 break-words [overflow-wrap:anywhere]">
            {row.original.name}
          </span>
        </div>
      ),
    },
    {
      id: 'rating',
      header: 'Recorded draft MMR',
      enableSorting: false,
      meta: {
        headClassName: 'w-24 md:w-40 whitespace-normal text-right',
        cellClassName: 'w-24 md:w-40 text-right tabular-nums',
      },
      cell: ({ row }) => row.original.rating,
    },
    {
      id: 'status',
      header: 'Status',
      enableSorting: false,
      meta: { headClassName: 'w-20', cellClassName: 'w-20' },
      cell: ({ row }) =>
        row.original.picked ? (
          <Badge
            variant="outline"
            className="border-pick/50 bg-pick-surface/30 text-pick"
          >
            Picked
          </Badge>
        ) : null,
    },
  ];
}

/** The frozen pool of players still available at a recorded checkpoint. */
export function RecordedAvailablePool({ context }: { context: PinnedContext }) {
  const headingId = useId();
  const view = recordedPool(context);
  const columns = useMemo(
    () => makePoolColumns(context.people),
    [context.people],
  );
  const recorded = view.status !== 'not_recorded';
  return (
    <section
      aria-labelledby={headingId}
      className="flex flex-col gap-2"
      data-testid="recorded-pool"
    >
      <h3
        id={headingId}
        className="text-xs md:text-sm font-medium text-muted-foreground"
      >
        {poolHeading(context, recorded)}
      </h3>
      {view.status === 'not_recorded' ? (
        <p
          className="text-sm text-muted-foreground"
          data-testid="recorded-pool-not-recorded"
        >
          Available players were not recorded for this checkpoint.
        </p>
      ) : view.status === 'loading' ? (
        <div
          className="flex flex-col gap-2"
          role="status"
          aria-label="Loading recorded players"
          data-testid="recorded-pool-loading"
        >
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-8 w-full" />
          ))}
        </div>
      ) : (
        <>
          <p className="text-xs text-muted-foreground">
            {view.organizationId == null
              ? NO_LEAGUE_RATING_SOURCE
              : LEAGUE_RATING_SOURCE}
          </p>
          <DataTable
            key={context.checkpoint.id}
            columns={columns}
            data={view.rows}
            getRowId={(row) => row.userId}
            getRowTestId={(row) => `recorded-pool-row-${row.userId}`}
            density="compact"
            pageSize={Math.max(view.rows.length, 1)}
            toolbarTestIdPrefix="recorded-pool"
            emptyMessage="No players were available."
            data-testid="recorded-pool-table"
          />
        </>
      )}
    </section>
  );
}
