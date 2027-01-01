import { useMemo } from 'react';

import type { RosterListView } from '~/components/events/rosters.generated';

import type { BoardRows } from './boardTypes';
import { groupFillByTier } from './rosterBoard';
import { ColumnHeader, EntryRows, TRACK } from './RosterColumn';

/** A roster's Waitlist column, in line order and grouped by fill tier. */
export function FillTierGroup({
  roster,
  rows,
}: {
  roster: RosterListView;
  rows: BoardRows;
}) {
  const { showHeadings, tiers } = useMemo(
    () => groupFillByTier(roster.fill),
    [roster.fill],
  );
  const ranks = useMemo(
    () =>
      new Map(
        tiers.flatMap((t) => t.entries.map((e) => [e.entry.signup, e.rank])),
      ),
    [tiers],
  );
  const rankOf = (entry: { signup: number }) => ranks.get(entry.signup);

  return (
    <div className={TRACK} data-testid={`roster-fill-${roster.key}`}>
      <ColumnHeader
        title="Waitlist"
        count={roster.fill.length}
        countTestId={`roster-fill-count-${roster.key}`}
      />
      {roster.fill.length === 0 && (
        <p className="py-3 text-center text-sm text-muted-foreground">
          No one on the waitlist.
        </p>
      )}
      {showHeadings ? (
        tiers.map((tier) => (
          <div
            key={tier.tier}
            className="flex flex-col gap-1.5"
            data-testid={`roster-fill-tier-${roster.key}-${tier.tier}`}
          >
            <h4 className="font-mono text-xs font-medium text-muted-foreground">
              +{tier.tier}
            </h4>
            <EntryRows
              entries={tier.entries.map((e) => e.entry)}
              rows={rows}
              context="fill"
              rosterKey={roster.key}
              rankOf={rankOf}
            />
          </div>
        ))
      ) : (
        <EntryRows
          entries={roster.fill}
          rows={rows}
          context="fill"
          rosterKey={roster.key}
          rankOf={rankOf}
        />
      )}
    </div>
  );
}
