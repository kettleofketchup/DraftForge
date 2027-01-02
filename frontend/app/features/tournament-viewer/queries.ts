import { useQuery } from '@tanstack/react-query';
import { isActivityFrame } from '~/lib/activity-session';
import { useActivityViewStore } from '~/store/activityViewStore';
import { useUserStore } from '~/store/userStore';
import { getTournamentViewer } from './api';
import { tournamentViewerKeys } from './queryKeys';

/** Server-side can_edit_tournament for the current user; false until it loads. */
export function useCanEditTournamentFromServer(
  tournamentPk: number | null | undefined,
): boolean {
  const viewerPk = useUserStore((state) => state.currentUser?.pk ?? null);
  // Discord Activity credentials are restricted to draft endpoints. The
  // Activity's own authenticated poll carries the tournament permission.
  const embedded = isActivityFrame();
  const canEditInActivity = useActivityViewStore((state) => {
    const tournament = state.drafts?.tournament;
    return (
      tournament?.id === tournamentPk &&
      tournament?.can_edit_tournament === true
    );
  });
  const { data } = useQuery({
    queryKey: tournamentViewerKeys.detail(tournamentPk ?? -1, viewerPk),
    queryFn: () => getTournamentViewer(tournamentPk!),
    enabled: !embedded && !!tournamentPk && !!viewerPk,
  });
  if (!viewerPk || !tournamentPk) return false;
  return embedded ? canEditInActivity : data?.can_edit_tournament === true;
}
