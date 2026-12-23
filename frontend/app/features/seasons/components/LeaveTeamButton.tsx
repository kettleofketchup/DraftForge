import { useState } from 'react';
import { toast } from 'sonner';
import { DestructiveButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { toastSeasonError, useRemoveMember } from '../mutations';
import { canLeaveTeam } from '../permissions';
import { useSeasonViewerPk } from '../queries';
import type { SeasonDetail, SeasonTeamOut } from '../schemas';

interface Props {
  season: SeasonDetail;
  team: SeasonTeamOut;
}

/** A non-captain member leaves the team, any time before the regular season. */
export function LeaveTeamButton({ season, team }: Props) {
  const viewerPk = useSeasonViewerPk();
  const remove = useRemoveMember(season);
  const [open, setOpen] = useState(false);
  if (viewerPk === null || !canLeaveTeam(season, team, viewerPk)) return null;

  const confirm = async () => {
    try {
      await remove.mutateAsync({ teamId: team.pk, userId: viewerPk });
      toast.success(`You left ${team.name}`);
      setOpen(false);
    } catch (err) {
      toastSeasonError(err, 'Could not leave the team');
    }
  };

  return (
    <>
      <DestructiveButton
        size="sm"
        type="button"
        onClick={() => setOpen(true)}
        data-testid="season-team-leave"
      >
        Leave team
      </DestructiveButton>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={`Leave ${team.name}?`}
        description={
          team.status === 'approved'
            ? 'The team goes back to a league admin for approval without you.'
            : 'The captain can add you again while the roster is open.'
        }
        confirmLabel="Leave team"
        variant="destructive"
        isLoading={remove.isPending}
        closeOnConfirm={false}
        onConfirm={confirm}
        confirmTestId="season-team-leave-confirm"
        contentTestId="season-team-leave-dialog"
      />
    </>
  );
}
