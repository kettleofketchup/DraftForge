import { useState } from 'react';
import { toast } from 'sonner';
import { DestructiveButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { toastSeasonError, useWithdrawTeam } from '../mutations';
import { canWithdrawTeam } from '../permissions';
import type { SeasonDetail, SeasonTeamOut } from '../schemas';

interface Props {
  season: SeasonDetail;
  team: SeasonTeamOut;
}

/** Captain withdraws their own team while the roster is unlocked. */
export function WithdrawTeamButton({ season, team }: Props) {
  const withdraw = useWithdrawTeam(season);
  const [open, setOpen] = useState(false);
  if (!canWithdrawTeam(season.viewer, team)) return null;

  const confirm = async () => {
    try {
      await withdraw.mutateAsync(team.pk);
      toast.success(`${team.name} withdrawn`);
      setOpen(false);
    } catch (err) {
      toastSeasonError(err, 'Could not withdraw the team');
    }
  };

  return (
    <>
      <DestructiveButton
        size="sm"
        type="button"
        onClick={() => setOpen(true)}
        data-testid="season-team-withdraw"
      >
        Withdraw team
      </DestructiveButton>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`Withdraw ${team.name}?`}
        description="Every member leaves the team and it cannot be reopened. To play this season you would register a new team."
        confirmLabel="Withdraw"
        variant="destructive"
        isLoading={withdraw.isPending}
        closeOnConfirm={false}
        onConfirm={confirm}
        confirmTestId="season-team-withdraw-confirm"
        contentTestId="season-team-withdraw-dialog"
      />
    </>
  );
}
