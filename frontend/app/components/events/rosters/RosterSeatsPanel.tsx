import { Armchair, Lock, LogOut, Trash2, UserPlus } from 'lucide-react';
import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import type { StaffRosterSeats } from '~/components/api/eventsAPI';
import type { EventSignupType } from '~/components/events/schemas';
import { DestructiveButton, SecondaryButton } from '~/components/ui/buttons';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import { useResolvedUsers } from '~/hooks/useResolvedUsers';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { GrantSeatDialog, type GrantCandidate } from './GrantSeatDialog';
import { HoldSeatDialog } from './HoldSeatDialog';
import { ReleaseSeatDialog } from './ReleaseSeatDialog';
import { RosterSeatChip } from './RosterSeatChip';
import { seatName, type SeatLike } from './seats';
import { useRosterSeatMutations, useStaffRosterSeats } from './useRosterSeats';

const log = getLogger('RosterSeatsPanel');

type StaffRoster = StaffRosterSeats['rosters'][number];

const GRANTABLE = new Set([
  'rsvp',
  'pending_approval',
  'approved',
  'confirmed',
  'waitlisted',
]);

/** Staff seat board: reserved, captain and held seats per roster, with their actions. */
export function RosterSeatsPanel({
  eventId,
  signups,
  canChange,
}: {
  eventId: number;
  /** Every signup of the event, for the Grant picker and occupant names. */
  signups: EventSignupType[];
  canChange: boolean;
}) {
  const { data } = useStaffRosterSeats(eventId, true);
  const mutations = useRosterSeatMutations(eventId);
  const [grantSeat, setGrantSeat] = useState<SeatLike | null>(null);
  const [releaseSeat, setReleaseSeat] = useState<SeatLike | null>(null);
  const [holdRoster, setHoldRoster] = useState<StaffRoster | null>(null);

  const userPks = useMemo(() => signups.map((s) => s.user), [signups]);
  const users = useResolvedUsers(userPks);
  const userByPk = useMemo(
    () => new Map(users.map((u) => [u.pk, u as UserType])),
    [users],
  );
  const signupById = useMemo(
    () => new Map(signups.map((s) => [s.id, s])),
    [signups],
  );
  const seatedIds = useMemo(
    () =>
      new Set(
        (data?.rosters ?? []).flatMap((r) =>
          [...r.seats, ...r.held]
            .map((s) => s.signup)
            .filter((id) => id != null),
        ),
      ),
    [data],
  );
  const candidates: GrantCandidate[] = useMemo(
    () =>
      signups.flatMap((signup) => {
        const user = userByPk.get(signup.user);
        if (!user || seatedIds.has(signup.id)) return [];
        if (!GRANTABLE.has(signup.status) || signup.commitment === 'maybe')
          return [];
        return [{ signup, user }];
      }),
    [signups, userByPk, seatedIds],
  );

  const occupantName = (seat: SeatLike | null): string => {
    const signup = seat?.signup != null ? signupById.get(seat.signup) : null;
    if (!signup) return 'The member';
    return DisplayName(userByPk.get(signup.user) ?? signup);
  };

  const fail = (action: string) => (error: unknown) => {
    log.warn('roster seat action failed', { action, eventId });
    toast.error(extractApiError(error) ?? `Could not ${action}`);
    return false;
  };

  if (!data) return null;
  const anySeats = data.rosters.some((r) => r.seats.length || r.held.length);

  return (
    <section
      className="space-y-2 rounded-lg border border-border/60 p-3"
      data-testid="roster-seats-panel"
      aria-label="Staff seats"
    >
      {anySeats && (
        <h3 className="text-sm font-semibold text-muted-foreground">
          Staff seats
        </h3>
      )}
      {data.rosters.map((roster) => (
        <div
          key={roster.id}
          className="flex flex-wrap items-center gap-2"
          data-testid={`roster-seats-${roster.key}`}
        >
          {data.rosters.length > 1 && (
            <span className="text-sm font-medium">{roster.name}</span>
          )}
          {[...roster.seats, ...roster.held].map((seat) => (
            <span
              key={seat.id}
              className="inline-flex items-center gap-1"
              title={seat.held_for_note || undefined}
            >
              <RosterSeatChip seat={seat} occupant={occupantName(seat)} />
              {seat.kind === 'held' && seat.held_for_note && (
                <span
                  className="text-xs text-muted-foreground"
                  data-testid={`roster-seat-note-${seat.id}`}
                >
                  for {seat.held_for_note}
                </span>
              )}
              {canChange && seat.signup == null && (
                <SecondaryButton
                  size="icon-mobile-sm"
                  aria-label={`Grant ${seatName(seat)} seat`}
                  data-testid={`roster-seat-grant-${seat.id}`}
                  onClick={() => setGrantSeat(seat)}
                >
                  <UserPlus className="size-3.5" aria-hidden />
                  <span className="hidden sm:inline ml-1">Grant</span>
                </SecondaryButton>
              )}
              {canChange && seat.signup != null && (
                <SecondaryButton
                  size="icon-mobile-sm"
                  aria-label={`Release ${seatName(seat)} seat`}
                  data-testid={`roster-seat-release-${seat.id}`}
                  onClick={() => setReleaseSeat(seat)}
                >
                  <LogOut className="size-3.5" aria-hidden />
                  <span className="hidden sm:inline ml-1">Release</span>
                </SecondaryButton>
              )}
              {canChange && seat.kind === 'held' && seat.signup == null && (
                <DestructiveButton
                  size="sm"
                  depth={false}
                  aria-label="Cancel hold"
                  data-testid={`roster-seat-cancel-${seat.id}`}
                  loading={
                    mutations.cancelHold.isPending &&
                    mutations.cancelHold.variables === seat.id
                  }
                  onClick={() =>
                    void mutations.cancelHold
                      .mutateAsync(seat.id)
                      .then(() => toast.success('Hold cancelled'))
                      .catch(fail('cancel the hold'))
                  }
                >
                  <Trash2 className="size-3.5" aria-hidden />
                </DestructiveButton>
              )}
            </span>
          ))}
          {canChange && (
            <SecondaryButton
              size="sm"
              className="ml-auto"
              data-testid={`roster-seat-hold-${roster.key}`}
              onClick={() => setHoldRoster(roster)}
            >
              <Lock className="size-3.5" aria-hidden />
              <span className="ml-1">Hold seat</span>
            </SecondaryButton>
          )}
          {!anySeats && !canChange && (
            <span className="text-sm text-muted-foreground">
              <Armchair className="mr-1 inline size-3.5" aria-hidden />
              No staff seats
            </span>
          )}
        </div>
      ))}
      <GrantSeatDialog
        open={grantSeat !== null}
        onOpenChange={(open) => !open && setGrantSeat(null)}
        seat={grantSeat}
        candidates={candidates}
        submitting={mutations.grant.isPending}
        onGrant={(values) =>
          grantSeat === null
            ? Promise.resolve(false)
            : mutations.grant
                .mutateAsync({ seatId: grantSeat.id, ...values })
                .then(() => {
                  toast.success(`${seatName(grantSeat)} seat granted`);
                  return true;
                })
                .catch(fail('grant the seat'))
        }
      />
      <ReleaseSeatDialog
        open={releaseSeat !== null}
        onOpenChange={(open) => !open && setReleaseSeat(null)}
        seat={releaseSeat}
        occupantName={occupantName(releaseSeat)}
        submitting={mutations.release.isPending}
        onRelease={(values) =>
          releaseSeat === null
            ? Promise.resolve(false)
            : mutations.release
                .mutateAsync({ seatId: releaseSeat.id, ...values })
                .then(() => {
                  toast.success(`${seatName(releaseSeat)} seat released`);
                  return true;
                })
                .catch(fail('release the seat'))
        }
      />
      <HoldSeatDialog
        open={holdRoster !== null}
        onOpenChange={(open) => !open && setHoldRoster(null)}
        rosterName={holdRoster?.name ?? ''}
        submitting={mutations.hold.isPending}
        onHold={(values) =>
          holdRoster === null
            ? Promise.resolve(false)
            : mutations.hold
                .mutateAsync({
                  rosterKey: holdRoster.key,
                  discord_id: values.discord_id || null,
                  note: values.note,
                })
                .then(() => {
                  toast.success(`Seat held on ${holdRoster.name}`);
                  return true;
                })
                .catch(fail('hold the seat'))
        }
      />
    </section>
  );
}
