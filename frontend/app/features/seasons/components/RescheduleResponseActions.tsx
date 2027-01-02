import { toast } from 'sonner';
import {
  DestructiveButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import { formatDateTime } from '../format';
import {
  toastSeasonError,
  useRespondReschedule,
  useWithdrawReschedule,
} from '../mutations';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';

interface Props {
  season: SeasonDetail;
  match: SeasonMatchOut;
}

/** The pending proposal with Accept/Decline (other captain) or Withdraw (proposer), from the viewer flags. */
export function RescheduleResponseActions({ season, match }: Props) {
  const respond = useRespondReschedule(season);
  const withdraw = useWithdrawReschedule(season);
  const proposal = match.pending_reschedule;
  const {
    can_respond_reschedule: canRespond,
    can_withdraw_reschedule: canWithdraw,
  } = match.viewer;
  if (!proposal || (!canRespond && !canWithdraw)) return null;
  const busy = respond.isPending || withdraw.isPending;
  const vars = { matchId: match.pk, proposalId: proposal.pk };

  const answer = async (accept: boolean) => {
    try {
      await respond.mutateAsync({ ...vars, accept });
      toast.success(accept ? 'New time accepted' : 'Proposal declined');
    } catch (err) {
      toastSeasonError(err, 'Could not answer the proposal');
    }
  };

  const pull = async () => {
    try {
      await withdraw.mutateAsync(vars);
      toast.success('Proposal withdrawn');
    } catch (err) {
      toastSeasonError(err, 'Could not withdraw the proposal');
    }
  };

  return (
    <div
      className="flex w-full flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center"
      data-testid={`season-match-reschedule-${match.pk}`}
    >
      <span className="text-sm text-muted-foreground">
        Proposed: {formatDateTime(proposal.proposed_at)}
      </span>
      {canRespond && (
        <>
          <PrimaryButton
            type="button"
            size="sm"
            disabled={busy}
            onClick={() => answer(true)}
            data-testid={`season-match-accept-reschedule-${match.pk}`}
          >
            Accept time
          </PrimaryButton>
          <SecondaryButton
            type="button"
            size="sm"
            disabled={busy}
            onClick={() => answer(false)}
            data-testid={`season-match-decline-reschedule-${match.pk}`}
          >
            Decline
          </SecondaryButton>
        </>
      )}
      {canWithdraw && (
        <DestructiveButton
          type="button"
          size="sm"
          disabled={busy}
          onClick={pull}
          data-testid={`season-match-withdraw-reschedule-${match.pk}`}
        >
          Withdraw proposal
        </DestructiveButton>
      )}
    </div>
  );
}
