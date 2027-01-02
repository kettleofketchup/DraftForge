import { queryOptions, useQuery } from '@tanstack/react-query';
import { getRosterView } from '~/components/api/eventsAPI';

export const rosterBoardKey = (eventId: number) =>
  ['event-signups', eventId, 'rosters'] as const;

export const rosterBoardQuery = (eventId: number) =>
  queryOptions({
    queryKey: rosterBoardKey(eventId),
    queryFn: () => getRosterView(eventId),
    staleTime: 5_000,
  });

export function useRosterBoard(eventId: number, opts?: { enabled?: boolean }) {
  return useQuery({ ...rosterBoardQuery(eventId), enabled: opts?.enabled });
}
