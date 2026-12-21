import { Undo2 } from 'lucide-react';
import { useState } from 'react';
import { toast } from 'sonner';
import { undoLastPick } from '~/components/api/api';
import { WarningButton } from '~/components/ui/buttons';
import { ConfirmDialog } from '~/components/ui/dialogs';
import { useCanManageCurrentTournament } from '~/hooks/useCanManageTournament';
import { useDialogOpener } from '~/hooks/useDialogOpener';
import type { TournamentType } from '~/index';
import { hydrateTournament } from '~/lib/hydrateTournament';
import { getLogger } from '~/lib/logger';
import { useUserStore } from '~/store/userStore';

const log = getLogger('undoPickButton');

export const UndoPickButton: React.FC = () => {
  const draft = useUserStore((state) => state.draft);
  const curDraftRound = useUserStore((state) => state.curDraftRound);
  const setTournament = useUserStore((state) => state.setTournament);
  const setDraft = useUserStore((state) => state.setDraft);
  const setCurDraftRound = useUserStore((state) => state.setCurDraftRound);
  const canManage = useCanManageCurrentTournament();
  const [isLoading, setIsLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const confirmOpener = useDialogOpener(open);

  // Only staff can undo picks
  if (!canManage) return null;

  // Only show if the current round has a pick made
  if (!draft?.pk || !curDraftRound?.choice) return null;

  const handleUndo = async () => {
    if (!draft?.pk) return;

    setIsLoading(true);
    try {
      const rawTournament = await undoLastPick({ draft_pk: draft.pk });
      const updatedTournament = hydrateTournament(
        rawTournament as TournamentType & { _users?: Record<number, unknown> },
      ) as TournamentType;

      setTournament(updatedTournament);
      if (updatedTournament.draft) {
        setDraft(updatedTournament.draft);
      }

      // Find the round that was undone (now has no choice)
      const undoneRound = updatedTournament.draft?.draft_rounds?.find(
        (r) => r.pk === updatedTournament.draft?.latest_round,
      );

      if (undoneRound) {
        setCurDraftRound(undoneRound);
      }

      toast.success('Pick undone successfully');
      log.info('Undo successful');
      setOpen(false);
    } catch (error: any) {
      const message = error?.response?.data?.error || 'Failed to undo pick';
      toast.error(message);
      log.error('Undo failed:', error);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <>
      <WarningButton
        loading={isLoading}
        {...confirmOpener()}
        onClick={() => setOpen(true)}
        data-testid="undoPickButton"
        size="icon-mobile"
        aria-label="Undo last pick"
      >
        <Undo2 className="h-4 w-4" />
        <span className="hidden sm:inline">Undo</span>
      </WarningButton>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="Undo Last Pick?"
        description="This will undo the last pick made in the draft. The player will be returned to the available pool and the round will be reset."
        confirmLabel="Undo Pick"
        variant="warning"
        isLoading={isLoading}
        onConfirm={handleUndo}
        confirmTestId="confirmUndoPickButton"
        cancelTestId="cancelUndoPickButton"
      />
    </>
  );
};
