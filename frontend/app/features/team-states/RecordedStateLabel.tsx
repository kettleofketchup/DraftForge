import { format } from 'date-fns';
import { History } from 'lucide-react';
import { Badge } from '~/components/ui/badge';
import type { PinnedDisplayTeam } from './view';

export function recordedAtLabel(recordedAt: string): string {
  return `Recorded ${format(new Date(recordedAt), 'PPp')}`;
}

export function RecordedStateLabel({ team }: { team: PinnedDisplayTeam }) {
  return (
    <div
      className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground"
      data-testid="pinned-state-label"
    >
      <Badge variant="outline">
        <History aria-hidden />
        Historical · Revision {team.revision}
      </Badge>
      <time dateTime={team.recordedAt}>{recordedAtLabel(team.recordedAt)}</time>
    </div>
  );
}
