import { useState } from 'react';
import { toast } from 'sonner';
import {
  DestructiveButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { SEASON_STATUS_LABELS } from '../format';
import { toastSeasonError, useTransitionSeason } from '../mutations';
import { allowedTransitions } from '../permissions';
import type { SeasonDetail, SeasonStatus } from '../schemas';
import { SeasonStatusBadge } from './SeasonStatusBadge';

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

export const LIFECYCLE_ORDER: readonly SeasonStatus[] = [
  'draft',
  'registration_open',
  'registration_closed',
  'regular_season',
  'playoffs',
  'completed',
];

export type TransitionButtonKind = 'primary' | 'secondary' | 'destructive';

export function transitionButton(
  from: SeasonStatus,
  to: SeasonStatus,
): TransitionButtonKind {
  if (to === 'cancelled') return 'destructive';
  if (LIFECYCLE_ORDER.indexOf(to) < LIFECYCLE_ORDER.indexOf(from)) {
    return 'secondary';
  }
  return 'primary';
}

const TRANSITION_BUTTONS = {
  primary: PrimaryButton,
  secondary: SecondaryButton,
  destructive: DestructiveButton,
} as const;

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
        <SeasonStatusBadge
          kind="season"
          status={season.status}
          data-testid="season-lifecycle-status"
        />
      </div>
      {next.length > 0 && (
        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
          {next.map((to) => {
            const ActionButton =
              TRANSITION_BUTTONS[transitionButton(season.status, to)];
            return (
              <ActionButton
                key={to}
                size="sm"
                onClick={() => setTarget(to)}
                data-testid={`season-transition-${to}`}
              >
                {TRANSITION_COPY[to].label}
              </ActionButton>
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
