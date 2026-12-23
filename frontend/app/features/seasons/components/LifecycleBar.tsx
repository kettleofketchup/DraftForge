import { useState } from 'react';
import { toast } from 'sonner';
import { Badge } from '~/components/ui/badge';
import { DestructiveButton, PrimaryButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { SEASON_STATUS_LABELS, SEASON_STATUS_VARIANT } from '../format';
import { toastSeasonError, useTransitionSeason } from '../mutations';
import { allowedTransitions } from '../permissions';
import type { SeasonDetail, SeasonStatus } from '../schemas';

interface TransitionCopy {
  label: string;
  title: string;
  description: string;
  destructive?: boolean;
}

export const TRANSITION_COPY: Record<SeasonStatus, TransitionCopy> = {
  draft: { label: 'Back to draft', title: '', description: '' },
  registration_open: {
    label: 'Open registration',
    title: 'Open registration?',
    description:
      'The season becomes public and captains can register teams until registration closes.',
  },
  registration_closed: {
    label: 'Close registration',
    title: 'Close registration?',
    description:
      'No new teams can register. Pending teams stay pending until you approve or reject them.',
  },
  regular_season: {
    label: 'Start regular season',
    title: 'Start the regular season?',
    description:
      'Starts the regular season and generates the schedule. Every team must be decided and every roster within the size limits.',
  },
  playoffs: {
    label: 'Start playoffs',
    title: 'Start the playoffs?',
    description:
      'Ends the regular season and builds the playoff bracket from the standings.',
  },
  completed: {
    label: 'Complete season',
    title: 'Complete the season?',
    description:
      'Closes the season. Results and standings become final and the champion is shown.',
  },
  cancelled: {
    label: 'Cancel season',
    title: 'Cancel the season?',
    description:
      'Open matches are cancelled and pending reschedules dropped. Completed results stay. This cannot be undone.',
    destructive: true,
  },
};

interface Props {
  season: SeasonDetail;
}

export function LifecycleBar({ season }: Props) {
  const [target, setTarget] = useState<SeasonStatus | null>(null);
  const transition = useTransitionSeason(season);
  const next = allowedTransitions(season.status, season.playoff_size);
  const copy = target ? TRANSITION_COPY[target] : null;

  async function confirm() {
    if (!target) return;
    try {
      await transition.mutateAsync(target);
      toast.success(
        `Season is now ${SEASON_STATUS_LABELS[target].toLowerCase()}`,
      );
      setTarget(null);
    } catch (err) {
      toastSeasonError(err, 'Could not change the season status');
      setTarget(null);
    }
  }

  return (
    <section
      className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between"
      data-testid="season-lifecycle"
    >
      <div className="flex items-center gap-2">
        <span className="text-sm text-muted-foreground">Status</span>
        <Badge
          variant={SEASON_STATUS_VARIANT[season.status]}
          data-testid="season-lifecycle-status"
        >
          {SEASON_STATUS_LABELS[season.status]}
        </Badge>
      </div>
      {next.length > 0 && (
        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
          {next.map((to) => {
            const Button = TRANSITION_COPY[to].destructive
              ? DestructiveButton
              : PrimaryButton;
            return (
              <Button
                key={to}
                size="sm"
                onClick={() => setTarget(to)}
                data-testid={`season-transition-${to}`}
              >
                {TRANSITION_COPY[to].label}
              </Button>
            );
          })}
        </div>
      )}
      {copy && (
        <ConfirmDialog
          open={target !== null}
          onOpenChange={(open) => {
            if (!open) setTarget(null);
          }}
          title={copy.title}
          description={copy.description}
          confirmLabel={copy.label}
          variant={copy.destructive ? 'destructive' : 'default'}
          isLoading={transition.isPending}
          closeOnConfirm={false}
          onConfirm={confirm}
          confirmTestId="season-transition-confirm"
          contentTestId="season-transition-dialog"
        />
      )}
    </section>
  );
}
