import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { useUserStore } from '~/store/userStore';
import { getTournamentViewer } from './api';
import { tournamentViewerKeys } from './queryKeys';
import type { TournamentViewer } from './schemas';

/** Viewer-specific tournament flags; disabled until a tournament and viewer exist. */
export function useTournamentViewer(
  tournamentPk: number | null | undefined,
): UseQueryResult<TournamentViewer> {
  const viewerPk = useUserStore((state) => state.currentUser?.pk ?? null);
  return useQuery({
    queryKey: tournamentViewerKeys.detail(tournamentPk ?? -1, viewerPk),
    queryFn: () => getTournamentViewer(tournamentPk!),
    enabled: !!tournamentPk && viewerPk !== null,
  });
}

/** Server-side can_edit_tournament for the current user; false until it loads. */
export function useCanEditTournamentFromServer(
  tournamentPk: number | null | undefined,
): boolean {
  return useTournamentViewer(tournamentPk).data?.can_edit_tournament === true;
}
