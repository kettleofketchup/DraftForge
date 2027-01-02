import { Lock } from 'lucide-react';
import type { ReactNode } from 'react';

import type {
  RosterEntry,
  RosterListView,
  RosterSeatView,
} from '~/components/events/rosters.generated';
import { SecondaryButton } from '~/components/ui/buttons';
import { cn } from '~/lib/utils';

import { BoardRow } from './BoardRow';
import type { BoardRows, BoardSeatActions } from './boardTypes';
import type { BoardRowContext } from './placeOptions';
import { mainEntries, mainSeatTiles, rosterCapacityLabel } from './rosterBoard';
import { RosterSeatTile } from './RosterSeatTile';

export const TRACK =
  '@container flex min-w-0 flex-col gap-2 rounded-lg border border-border bg-base-300 p-3';

export function ColumnHeader({
  title,
  count,
  countTestId,
  actions,
  className,
}: {
  title: ReactNode;
  count: ReactNode;
  countTestId: string;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn('flex h-10 min-w-0 items-center gap-2', className)}>
      <h3 className="min-w-0 truncate text-sm font-semibold">{title}</h3>
      <span
        className="shrink-0 font-mono text-xs text-muted-foreground"
        data-testid={countTestId}
      >
        {count}
      </span>
      {actions && (
        <div className="ml-auto flex shrink-0 items-center gap-1">
          {actions}
        </div>
      )}
    </header>
  );
}

export function EntryRows({
  entries,
  rows,
  context,
  rosterKey,
  seatOf,
  rankOf,
  empty,
}: {
  entries: RosterEntry[];
  rows: BoardRows;
  context: BoardRowContext;
  rosterKey: string | null;
  seatOf?: (entry: RosterEntry) => RosterSeatView | undefined;
  rankOf?: (entry: RosterEntry) => number | undefined;
  empty?: string;
}) {
  if (entries.length === 0) {
    return empty ? (
      <p className="py-3 text-center text-sm text-muted-foreground">{empty}</p>
    ) : null;
  }
  return (
    <ul className="flex flex-col gap-1.5">
      {entries.map((entry) => {
        const signup = rows.signupOf(entry);
        const extras = signup ? rows.extrasFor(signup) : undefined;
        return (
          <li key={entry.signup}>
            <BoardRow
              entry={entry}
              signup={signup}
              context={context}
              rank={rankOf?.(entry)}
              isAdmin={rows.isAdmin}
              seat={seatOf?.(entry)}
              extraBadges={extras?.badges}
              extraBadgeLabels={extras?.labels}
              place={rows.placeFor(entry, context, rosterKey)}
            />
          </li>
        );
      })}
    </ul>
  );
}

export function SeatTiles({
  seats,
  seatActions,
}: {
  seats: RosterSeatView[];
  seatActions: BoardSeatActions;
}) {
  return (
    <ul className="grid grid-cols-1 gap-2 @lg:grid-cols-2">
      {seats.map((seat) => (
        <RosterSeatTile
          key={seat.id}
          seat={seat}
          occupant={seatActions.occupantOf(seat)}
          note={seat.kind === 'held' ? seat.held_for_note : undefined}
          canChange={seatActions.canChange}
          cancelling={seatActions.cancellingId === seat.id}
          onGrant={() => seatActions.onGrant(seat)}
          onRelease={() => seatActions.onRelease(seat)}
          onCancelHold={() => seatActions.onCancelHold(seat)}
        />
      ))}
    </ul>
  );
}

/** A roster's Main column: seats, held seats and seated members. */
export function RosterColumn({
  roster,
  heading,
  hasPriority,
  rows,
  seatActions,
}: {
  roster: RosterListView;
  heading: string;
  hasPriority: boolean;
  rows: BoardRows;
  seatActions: BoardSeatActions;
}) {
  const tiles = mainSeatTiles(roster, hasPriority);
  const entries = mainEntries(roster, hasPriority);
  const allSeats = [...tiles, ...roster.held];
  const filled = allSeats.filter((s) => s.signup !== null).length;
  const showPanel =
    seatActions.canChange || tiles.length > 0 || roster.held.length > 0;
  const seatOf = (entry: RosterEntry) =>
    roster.seats.find((s) => s.signup === entry.signup);

  const header = (
    <ColumnHeader
      title={heading}
      count={rosterCapacityLabel(roster, roster.main.length)}
      countTestId={`roster-main-count-${roster.key}`}
      actions={
        seatActions.canChange && (
          <SecondaryButton
            size="sm"
            data-testid={`roster-seat-hold-${roster.key}`}
            onClick={() => seatActions.onHold(roster)}
          >
            <Lock className="size-3.5" aria-hidden />
            Hold seat
          </SecondaryButton>
        )
      }
    />
  );

  return (
    <div className={TRACK} data-testid={`roster-main-${roster.key}`}>
      {showPanel ? (
        <div className="flex flex-col gap-2" data-testid="roster-seats-panel">
          {header}
          {allSeats.length > 0 && (
            <span
              className="text-xs text-muted-foreground"
              data-testid="roster-seats-count"
            >
              {filled} of {allSeats.length} filled
            </span>
          )}
          {tiles.length > 0 && (
            <SeatTiles seats={tiles} seatActions={seatActions} />
          )}
          {roster.held.length > 0 && (
            <div
              className="flex flex-col gap-1.5"
              data-testid={`roster-held-${roster.key}`}
            >
              <h4 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Held
              </h4>
              <SeatTiles seats={roster.held} seatActions={seatActions} />
            </div>
          )}
        </div>
      ) : (
        header
      )}
      <EntryRows
        entries={entries}
        rows={rows}
        context="main"
        rosterKey={roster.key}
        seatOf={seatOf}
        empty="No sign ups yet."
      />
    </div>
  );
}
