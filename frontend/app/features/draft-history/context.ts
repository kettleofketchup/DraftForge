import { useCallback, useMemo } from 'react';
import type { DraftRoundType } from '~/components/teamdraft/types';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import { useDraftCheckpoint } from './queries';
import {
  boundPin,
  resolveDisplayContext,
  type DraftDisplayContext,
} from './selection';

/** The draft display context shared by every draft section: live, a pinned checkpoint, or unavailable. */
export function useDraftDisplayContext(): DraftDisplayContext {
  const tournamentId = useUserStore((s) => s.tournament?.pk ?? null);
  const draftId = useUserStore((s) => s.draft?.pk ?? null);
  const pin = useTournamentStore((s) => s.draftHistory);
  const bound = boundPin(pin, tournamentId, draftId);
  const checkpointId =
    bound?.selection.mode === 'pinned' ? bound.selection.checkpointId : null;
  const detail = useDraftCheckpoint(
    checkpointId ? draftId : null,
    checkpointId,
  );
  const data = detail.isError ? null : detail.data;
  return useMemo(
    () =>
      resolveDisplayContext({
        pin: bound,
        tournamentId,
        draftId,
        detail: data,
      }),
    [bound, tournamentId, draftId, data],
  );
}

export function useIsLiveDraftContext(): boolean {
  return useDraftDisplayContext().mode === 'live';
}

/** Clears the pinned selection and follows the live draft again. */
export function returnToLive(): void {
  useTournamentStore.getState().clearDraftHistory();
  useTournamentStore.getState().setAutoAdvance(true);
  const { draft, setCurDraftRound } = useUserStore.getState();
  const latest = draft?.draft_rounds?.find((r) => r.pk === draft.latest_round);
  if (latest) setCurDraftRound(latest as DraftRoundType);
}

export function useReturnToLive(): () => void {
  return useCallback(() => returnToLive(), []);
}
