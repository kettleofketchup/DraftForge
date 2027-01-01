import { useMemo } from 'react';

import { discordColorHex } from '~/components/discord/colors';
import type { RosterListView } from '~/components/events/rosters.generated';
import { cn } from '~/lib/utils';

import type { BoardRows, BoardSeatActions } from './boardTypes';
import { priorityGroups } from './rosterBoard';
import { ColumnHeader, EntryRows, SeatTiles, TRACK } from './RosterColumn';

/** Every priority seat group of a roster: a row above the tracks (md) or a right rail (xl). */
export function PriorityRail({
  roster,
  rows,
  seatActions,
}: {
  roster: RosterListView;
  rows: BoardRows;
  seatActions: BoardSeatActions;
}) {
  const groups = useMemo(() => priorityGroups(roster), [roster]);
  const key = roster.key;
  return (
    <div
      data-testid={`roster-priority-${key}`}
      className="order-last flex min-w-0 flex-col gap-4 md:order-first md:col-span-2 md:flex-row md:flex-wrap xl:col-span-1 xl:col-start-3 xl:row-start-1 xl:flex-col xl:flex-nowrap"
    >
      {groups.map((group) => {
        const hex = discordColorHex(group.color);
        const filled = group.seats.filter((s) => s.signup !== null).length;
        return (
          <div
            key={group.groupKey}
            data-testid={`roster-priority-${key}-${group.groupKey}`}
            className={cn(TRACK, 'md:min-w-64 md:flex-1 xl:flex-none')}
          >
            <ColumnHeader
              title={
                <span className="flex min-w-0 items-center gap-2">
                  <span
                    aria-hidden
                    data-testid={`roster-priority-swatch-${key}-${group.groupKey}`}
                    className={cn(
                      'size-3 shrink-0 rounded-full',
                      !hex && 'bg-muted',
                    )}
                    style={hex ? { backgroundColor: hex } : undefined}
                  />
                  <span
                    className="truncate"
                    data-testid={`roster-priority-heading-${key}-${group.groupKey}`}
                  >
                    {group.heading}
                  </span>
                </span>
              }
              count={`${filled}/${group.seats.length}`}
              countTestId={`roster-priority-count-${key}-${group.groupKey}`}
            />
            <EntryRows
              entries={group.entries}
              rows={rows}
              context="priority"
              rosterKey={key}
              seatOf={(entry) =>
                group.seats.find((s) => s.signup === entry.signup)
              }
            />
            <SeatTiles seats={group.seats} seatActions={seatActions} />
          </div>
        );
      })}
    </div>
  );
}
