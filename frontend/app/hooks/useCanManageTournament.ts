import { useCanEditTournamentFromServer } from '~/features/tournament-viewer/queries';
import { canEditTournament } from '~/lib/tournamentPermissions';
import { useUserStore } from '~/store/userStore';

export type TournamentScopeRef =
  | {
      pk?: number | null;
      league_pk?: number | null;
      organization_pk?: number | null;
    }
  | null
  | undefined;

/**
 * A host or helper can manage just this tournament without an org or league
 * role. Use the viewer-specific result for those grants, keeping shared
 * tournament and draft responses independent of the signed-in account.
 */
export function useCanManageTournament(
  tournament: TournamentScopeRef,
): boolean {
  const currentUser = useUserStore((s) => s.currentUser);
  const hasStaffRole = canEditTournament(currentUser, {
    leaguePk: tournament?.league_pk,
    leagueOrgPk: tournament?.organization_pk,
  });
  const canEdit = useCanEditTournamentFromServer(
    hasStaffRole ? null : tournament?.pk,
  );
  return hasStaffRole || canEdit;
}

/** {@link useCanManageTournament} for the tournament in the user store. */
export function useCanManageCurrentTournament(): boolean {
  const tournament = useUserStore((s) => s.tournament);
  return useCanManageTournament(tournament);
}
