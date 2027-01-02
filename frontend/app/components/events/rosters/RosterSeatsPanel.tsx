import { Lock } from 'lucide-react';
import { Fragment, useCallback, useMemo, useState } from 'react';
import { toast } from 'sonner';
import type { OverrideAcknowledgement } from '~/components/api/overridesAPI';
import { OverrideWarningDialog } from '~/components/events/OverrideWarningDialog';
import type { EventRosterOut } from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';
import {
  isOverrideCancelled,
  useOverridePromise,
} from '~/components/events/useOverridePromise';
import type { OrganizationType } from '~/components/organization/schemas';
import { SecondaryButton } from '~/components/ui/buttons';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import { useResolvedUsers } from '~/hooks/useResolvedUsers';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';
import { GrantSeatDialog, type GrantCandidate } from './GrantSeatDialog';
import { HoldSeatDialog } from './HoldSeatDialog';
import { ReleaseSeatDialog } from './ReleaseSeatDialog';
import { RosterSeatTile, type SeatOccupant } from './RosterSeatTile';
import { seatName, type SeatLike } from './seats';
import { useRosterSeatMutations, useStaffRosterSeats } from './useRosterSeats';

const log = getLogger('RosterSeatsPanel');

const GRANTABLE = new Set([
  'rsvp',
  'pending_approval',
  'approved',
  'confirmed',
  'waitlisted',
]);

export const GRANT_CANCELLED = 'Not granted: the override was cancelled.';

type GrantRequest = {
  seatId: number;
  signup_id: number;
  name: string;
};

const grantSubject = ({ name }: GrantRequest): string => `seating ${name}`;

/** Staff seat board: reserved, captain and held seats per roster, with their actions. */
export function RosterSeatsPanel({
  eventId,
  rosters,
  signups,
  canChange,
  organization,
}: {
  eventId: number;
  /** For the override dialog's settings link. */
  organization?: OrganizationType | null;
  /** The event payload's rosters; staff notes on held seats load separately. */
  rosters: EventRosterOut[];
  /** Every signup of the event, for the Grant picker and occupant names. */
  signups: EventSignupType[];
  canChange: boolean;
}) {
  const hasHeld = rosters.some((r) => r.seats.some((s) => s.kind === 'held'));
  const { data: staffView } = useStaffRosterSeats(eventId, hasHeld);
  const notes = useMemo(
    () =>
      new Map(
        (staffView?.rosters ?? []).flatMap((r) =>
          r.held.map((seat) => [seat.id, seat.held_for_note] as const),
        ),
      ),
    [staffView],
  );
  const mutations = useRosterSeatMutations(eventId);
  const { mutateAsync: grantMutate } = mutations.grant;
  const sendGrant = useCallback(
    ({
      seatId,
      signup_id,
      reason,
      acknowledged_codes,
    }: GrantRequest & OverrideAcknowledgement) =>
      grantMutate({
        seatId,
        signup_id,
        reason: reason ?? '',
        ...(acknowledged_codes.length ? { acknowledged_codes } : {}),
      }),
    [grantMutate],
  );
  const grantOverride = useOverridePromise(sendGrant, grantSubject, {
    cancelledMessage: GRANT_CANCELLED,
  });
  const [grantSeat, setGrantSeat] = useState<SeatLike | null>(null);
  const [releaseSeat, setReleaseSeat] = useState<SeatLike | null>(null);
  const [holdRoster, setHoldRoster] = useState<EventRosterOut | null>(null);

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
        rosters.flatMap((r) =>
          r.seats.map((s) => s.signup).filter((id) => id != null),
        ),
      ),
    [rosters],
  );
  const candidates: GrantCandidate[] = useMemo(
    () =>
      signups.flatMap((signup) => {
        const user = userByPk.get(signup.user);
        if (!user || seatedIds.has(signup.id)) return [];
        if (signup.status !== 'tentative' && !GRANTABLE.has(signup.status))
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

  const ordered = [...rosters].sort((a, b) => a.order - b.order || a.id - b.id);
  const allSeats = ordered.flatMap((r) => r.seats);
  const filled = allSeats.filter((s) => s.signup != null).length;
  const multi = ordered.length > 1;

  const holdButton = (roster: EventRosterOut, named = false) => (
    <SecondaryButton
      size="sm"
      data-testid={`roster-seat-hold-${roster.key}`}
      onClick={() => setHoldRoster(roster)}
    >
      <Lock className="size-3.5" aria-hidden />
      {named ? `Hold seat on ${roster.name}` : 'Hold seat'}
    </SecondaryButton>
  );

  const occupantOf = (seat: SeatLike): SeatOccupant | null => {
    const signup = seat.signup != null ? signupById.get(seat.signup) : null;
    if (!signup) return null;
    return { signup, user: userByPk.get(signup.user) ?? null };
  };

  const dialogs = (
    <>
      <GrantSeatDialog
        open={grantSeat !== null}
        onOpenChange={(open) => !open && setGrantSeat(null)}
        seat={grantSeat}
        candidates={candidates}
        submitting={mutations.grant.isPending}
        onGrant={(values) =>
          grantSeat === null
            ? Promise.resolve(false)
            : grantOverride
                .run(
                  {
                    seatId: grantSeat.id,
                    signup_id: values.signup_id,
                    name: occupantName({
                      ...grantSeat,
                      signup: values.signup_id,
                    }),
                  },
                  values.reason,
                )
                .then(() => {
                  toast.success(`${seatName(grantSeat)} seat granted`);
                  return true;
                })
                .catch((error: unknown) =>
                  isOverrideCancelled(error)
                    ? false
                    : fail('grant the seat')(error),
                )
        }
      />
      <OverrideWarningDialog
        {...grantOverride.dialogProps}
        organization={organization ?? null}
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
    </>
  );

  if (allSeats.length === 0) {
    if (!canChange) return null;
    return (
      <>
        {ordered.map((roster) => (
          <Fragment key={roster.id}>{holdButton(roster, multi)}</Fragment>
        ))}
        {dialogs}
      </>
    );
  }

  return (
    <section
      className="flex flex-col gap-3 rounded-lg border border-border bg-base-300 p-3 sm:p-4"
      data-testid="roster-seats-panel"
      aria-labelledby="roster-seats-title"
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-baseline gap-2">
          <h3 id="roster-seats-title" className="text-sm font-semibold">
            Staff seats
          </h3>
          <span
            className="text-xs text-muted-foreground"
            data-testid="roster-seats-count"
          >
            {filled} of {allSeats.length} filled
          </span>
        </div>
        {canChange && !multi && holdButton(ordered[0])}
      </header>
      {ordered.map((roster) => (
        <div
          key={roster.id}
          className="flex flex-col gap-2"
          data-testid={`roster-seats-${roster.key}`}
        >
          {multi && (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                {roster.name}
              </h4>
              {canChange && holdButton(roster)}
            </div>
          )}
          {roster.seats.length > 0 && (
            <ul className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
              {[...roster.seats]
                .sort(
                  (a, b) =>
                    Number(a.kind === 'held') - Number(b.kind === 'held'),
                )
                .map((seat) => (
                  <RosterSeatTile
                    key={seat.id}
                    seat={seat}
                    occupant={occupantOf(seat)}
                    note={seat.kind === 'held' ? notes.get(seat.id) : undefined}
                    canChange={canChange}
                    cancelling={
                      mutations.cancelHold.isPending &&
                      mutations.cancelHold.variables === seat.id
                    }
                    onGrant={() => setGrantSeat(seat)}
                    onRelease={() => setReleaseSeat(seat)}
                    onCancelHold={() =>
                      void mutations.cancelHold
                        .mutateAsync(seat.id)
                        .then(() => toast.success('Hold cancelled'))
                        .catch(fail('cancel the hold'))
                    }
                  />
                ))}
            </ul>
          )}
        </div>
      ))}
      {dialogs}
    </section>
  );
}
