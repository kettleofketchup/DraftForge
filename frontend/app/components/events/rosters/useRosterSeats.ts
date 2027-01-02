import {
  useMutation,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import {
  cancelRosterSeatHold,
  grantRosterSeat,
  holdRosterSeat,
  releaseRosterSeat,
} from '~/components/api/eventsAPI';
import type {
  GrantSeatIn,
  ReleaseSeatIn,
} from '~/components/events/rosters.generated';
import { invalidateSignupHistory } from '~/hooks/useEvent';

function invalidateSeats(queryClient: QueryClient, eventId: number): void {
  void queryClient.invalidateQueries({ queryKey: ['event', eventId] });
  void queryClient.invalidateQueries({ queryKey: ['event-signups', eventId] });
  invalidateSignupHistory(queryClient, eventId);
}

export function useRosterSeatMutations(eventId: number) {
  const queryClient = useQueryClient();
  const onSuccess = () => invalidateSeats(queryClient, eventId);
  return {
    hold: useMutation({
      mutationFn: (vars: {
        rosterKey: string;
        discord_id: string | null;
        note: string;
      }) =>
        holdRosterSeat(eventId, vars.rosterKey, {
          discord_id: vars.discord_id,
          note: vars.note,
        }),
      onSuccess,
    }),
    grant: useMutation({
      mutationFn: ({ seatId, ...body }: GrantSeatIn & { seatId: number }) =>
        grantRosterSeat(seatId, body),
      onSuccess,
    }),
    release: useMutation({
      mutationFn: ({ seatId, ...body }: ReleaseSeatIn & { seatId: number }) =>
        releaseRosterSeat(seatId, body),
      onSuccess,
    }),
    cancelHold: useMutation({
      mutationFn: (seatId: number) => cancelRosterSeatHold(seatId),
      onSuccess,
    }),
  };
}
