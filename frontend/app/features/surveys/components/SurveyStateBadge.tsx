import { Badge } from '~/components/ui/badge';
import { cn } from '~/lib/utils';

const STATES: Record<string, { label: string; className: string }> = {
  waiting: {
    label: 'Waiting for the event to end',
    className: 'border-border text-muted-foreground',
  },
  scheduled: {
    label: 'Scheduled',
    className: 'border-primary/50 text-primary',
  },
  open: { label: 'Open', className: 'border-success/50 text-success' },
  paused: { label: 'Paused', className: 'border-warning/50 text-warning' },
  closed: { label: 'Closed', className: 'border-border text-muted-foreground' },
  cancelled: {
    label: 'Cancelled',
    className: 'border-destructive/50 text-destructive',
  },
};

const LABELS: Record<string, string> = {
  in_flight: 'In flight',
  retry: 'Retrying',
  held: 'Held',
};

/** Human label for a backend state or reason code such as `in_flight`. */
export function stateLabel(state: string): string {
  const known = LABELS[state] ?? STATES[state]?.label;
  if (known) return known;
  const words = state.replaceAll('_', ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function SurveyStateBadge({
  state,
  testId = 'event-survey-state',
}: {
  state: string;
  testId?: string;
}) {
  return (
    <Badge
      variant="outline"
      className={cn(STATES[state]?.className)}
      data-testid={testId}
    >
      {stateLabel(state)}
    </Badge>
  );
}
