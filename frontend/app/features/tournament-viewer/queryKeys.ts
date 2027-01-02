import type { QueryClient } from '@tanstack/react-query';

export const tournamentViewerKeys = {
  tournament: (tournamentPk: number) =>
    ['tournament-viewer', tournamentPk] as const,
  detail: (tournamentPk: number, viewerPk: number | null) =>
    [...tournamentViewerKeys.tournament(tournamentPk), viewerPk] as const,
};

export function invalidateTournamentAccess(
  client: Pick<QueryClient, 'invalidateQueries'>,
  tournamentPk: number,
) {
  void client.invalidateQueries({
    queryKey: tournamentViewerKeys.tournament(tournamentPk),
  });
  void client.invalidateQueries({ queryKey: ['tournaments'] });
}
