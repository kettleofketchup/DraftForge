import { useState } from 'react';
import {
  ConfirmButton,
  DestructiveButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';
import { staffActions } from './matchActionRules';
import { ReportResponseActions } from './ReportResponseActions';
import { ReportResultDialog } from './ReportResultDialog';
import { RescheduleDialog } from './RescheduleDialog';
import { RescheduleResponseActions } from './RescheduleResponseActions';
import { useStaffMatchDialogs } from './StaffMatchDialogs';

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
}

/** A match card's actions, driven only by the server's per-match viewer flags. */
export function MatchActions({ season, match }: Props) {
  const [dialog, setDialog] = useState<'report' | 'reschedule' | null>(null);
  const staff = useStaffMatchDialogs(season);
  const { can_report: canReport, can_propose_reschedule: canPropose } =
    match.viewer;
  const close = (open: boolean) => {
    if (!open) setDialog(null);
  };

  return (
    <div
      className="flex w-full flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center"
      data-testid={`season-match-actions-${match.pk}`}
    >
      {canReport && (
        <PrimaryButton
          type="button"
          size="sm"
          onClick={() => setDialog('report')}
          data-testid={`season-match-report-${match.pk}`}
        >
          Report result
        </PrimaryButton>
      )}
      <ReportResponseActions season={season} match={match} />
      {staffActions(match, season).map((a) => {
        const props = {
          type: 'button' as const,
          size: 'sm' as const,
          onClick: () => staff.open(a.kind, match),
        };
        if (a.confirm)
          return (
            <ConfirmButton
              key={a.kind}
              variant="success"
              {...props}
              data-testid={a.testId}
            >
              {a.label}
            </ConfirmButton>
          );
        const ActionButton = a.destructive
          ? DestructiveButton
          : SecondaryButton;
        return (
          <ActionButton key={a.kind} {...props} data-testid={a.testId}>
            {a.label}
          </ActionButton>
        );
      })}
      {canPropose && (
        <SecondaryButton
          type="button"
          size="sm"
          onClick={() => setDialog('reschedule')}
          data-testid={`season-match-propose-${match.pk}`}
        >
          Propose new time
        </SecondaryButton>
      )}
      <RescheduleResponseActions season={season} match={match} />
      {dialog === 'report' && (
        <ReportResultDialog
          season={season}
          match={match}
          onOpenChange={close}
        />
      )}
      {dialog === 'reschedule' && (
        <RescheduleDialog season={season} match={match} onOpenChange={close} />
      )}
      {staff.dialogs}
    </div>
  );
}
