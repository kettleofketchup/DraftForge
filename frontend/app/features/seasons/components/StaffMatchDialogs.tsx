import { useCallback, useState, type ReactNode } from 'react';
import { toast } from 'sonner';
import { ConfirmDialog } from '~/components/ui/dialogs';
import {
  toastSeasonError,
  useConfirmMatch,
  useRejectReport,
} from '../mutations';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';
import { CancelMatchDialog } from './CancelMatchDialog';
import { reportedScore } from './GameRows';
import { StaffResultDialog } from './StaffResultDialog';
import { StaffScheduleDialog } from './StaffScheduleDialog';

export type StaffDialogKind =
  | 'confirm'
  | 'reject'
  | 'result'
  | 'schedule'
  | 'cancel';

export interface StaffMatchDialogs {
  open: (kind: StaffDialogKind, match: SeasonMatchOut) => void;
  dialogs: ReactNode;
}

function confirmCopy(match: SeasonMatchOut): {
  description: string;
  variant: 'default' | 'warning';
} {
  const score = reportedScore(match);
  if (match.report_response === 'disputed')
    return {
      description: `${score}. The opponent disputes it: “${match.report_dispute_reason || 'no reason given'}”.`,
      variant: 'warning',
    };
  if (match.report_response === 'acknowledged')
    return {
      description: `${score}. The opponent acknowledged it.`,
      variant: 'default',
    };
  return {
    description: `${score}. The opponent has not acknowledged this report yet; check it before confirming.`,
    variant: 'warning',
  };
}

/** Confirm/Reject/Set result/Set time/Cancel dialogs, shared by match cards and the reported queue. */
export function useStaffMatchDialogs(season: SeasonDetail): StaffMatchDialogs {
  const [target, setTarget] = useState<{
    kind: StaffDialogKind;
    match: SeasonMatchOut;
  } | null>(null);
  const confirm = useConfirmMatch(season);
  const reject = useRejectReport(season);
  const close = () => setTarget(null);
  const onOpenChange = (open: boolean) => {
    if (!open) close();
  };

  const run = async (action: 'confirm' | 'reject', match: SeasonMatchOut) => {
    try {
      if (action === 'confirm') {
        await confirm.mutateAsync({ match });
        toast.success('Result confirmed');
      } else {
        await reject.mutateAsync({ match });
        toast.success('Report rejected; the match is open again');
      }
      close();
    } catch (err) {
      toastSeasonError(
        err,
        action === 'confirm'
          ? 'Could not confirm the result'
          : 'Could not reject the report',
      );
    }
  };

  let dialogs: ReactNode = null;
  if (target) {
    const { kind, match } = target;
    if (kind === 'confirm') {
      const copy = confirmCopy(match);
      dialogs = (
        <ConfirmDialog
          open
          onOpenChange={onOpenChange}
          title="Confirm this result?"
          description={copy.description}
          confirmLabel="Confirm result"
          variant={copy.variant}
          isLoading={confirm.isPending}
          closeOnConfirm={false}
          onConfirm={() => run('confirm', match)}
          confirmTestId="season-confirm-report-confirm"
          contentTestId="season-confirm-report-dialog"
          descriptionTestId="season-confirm-report-description"
        />
      );
    } else if (kind === 'reject') {
      dialogs = (
        <ConfirmDialog
          open
          onOpenChange={onOpenChange}
          title="Reject this report?"
          description={`${reportedScore(match)}. The match goes back to scheduled and the captains can report again.`}
          confirmLabel="Reject report"
          variant="destructive"
          isLoading={reject.isPending}
          closeOnConfirm={false}
          onConfirm={() => run('reject', match)}
          confirmTestId="season-reject-report-confirm"
          contentTestId="season-reject-report-dialog"
        />
      );
    } else if (kind === 'result') {
      dialogs = (
        <StaffResultDialog
          season={season}
          match={match}
          onOpenChange={onOpenChange}
        />
      );
    } else if (kind === 'schedule') {
      dialogs = (
        <StaffScheduleDialog
          season={season}
          match={match}
          onOpenChange={onOpenChange}
        />
      );
    } else {
      dialogs = (
        <CancelMatchDialog
          season={season}
          match={match}
          onOpenChange={onOpenChange}
        />
      );
    }
  }

  const open = useCallback(
    (kind: StaffDialogKind, match: SeasonMatchOut) =>
      setTarget({ kind, match }),
    [],
  );
  return { open, dialogs };
}
