import type { RosterEntry } from '~/components/events/rosters.generated';

import type { BoardRows } from './boardTypes';
import type { BoardRowContext } from './placeOptions';
import { ColumnHeader, EntryRows, TRACK } from './RosterColumn';

export type HoldingPanelProps = {
  entries: RosterEntry[];
  rows: BoardRows;
};

/** Event-level list of members not on any roster yet; hidden when empty. */
export function HoldingPanel({
  testId,
  countTestId,
  title,
  entries,
  rows,
  context,
}: HoldingPanelProps & {
  testId: string;
  countTestId: string;
  title: string;
  context: Extract<BoardRowContext, 'awaiting' | 'out_of_range'>;
}) {
  if (entries.length === 0) return null;
  return (
    <section className={TRACK} data-testid={testId}>
      <ColumnHeader
        title={title}
        count={entries.length}
        countTestId={countTestId}
      />
      <EntryRows
        entries={entries}
        rows={rows}
        context={context}
        rosterKey={null}
      />
    </section>
  );
}
