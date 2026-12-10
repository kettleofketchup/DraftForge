import { History } from 'lucide-react';
import type { DraftDisplayContext } from './selection';

type HistoryContext = Exclude<DraftDisplayContext, { mode: 'live' }>;

export function historyHeaderText(context: HistoryContext): string {
  switch (context.mode) {
    case 'pinned': {
      const { pick_number, rounds } = context.checkpoint;
      return pick_number != null
        ? `Recorded pick ${pick_number} of ${rounds.length}`
        : 'Recorded checkpoint';
    }
    case 'loading':
      return 'Loading history…';
    case 'unavailable':
      return context.pickNumber != null
        ? `History · Pick ${context.pickNumber} not recorded`
        : 'History · Not recorded';
  }
}

/** Header label shown instead of the Live/Auto controls while a recorded checkpoint is in view. */
export function HistoryHeaderBadge({ context }: { context: HistoryContext }) {
  return (
    <span
      className="inline-flex shrink-0 items-center gap-1 rounded-md border border-info bg-info/15 px-2 py-0.5 text-xs font-medium text-info"
      data-testid="draft-header-history"
      role="status"
    >
      <History className="h-3 w-3" aria-hidden />
      {historyHeaderText(context)}
    </span>
  );
}
