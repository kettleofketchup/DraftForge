import { useChannelAccess } from './queries';

/** Whether the viewer manages this tournament's Discord channels; the panel gates on the same query. */
export function useTournamentDiscordAccess(
  tournamentId: number | null | undefined,
): { allowed: boolean; pending: boolean } {
  return useChannelAccess({ kind: 'tournament', id: tournamentId ?? 0 });
}
