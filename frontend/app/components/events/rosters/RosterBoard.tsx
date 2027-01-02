import type { ReactNode } from 'react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';

import { useSignupRowActions } from '~/components/events/page/SignupActionsProvider';
import {
  SignupStaffBadges,
  signupStaffBadgeLabels,
  useSignupRecheck,
} from '~/components/events/page/SignupStaffBadges';
import type {
  RosterEntry,
  RosterListView,
  RosterSeatView,
  RosterView,
} from '~/components/events/rosters.generated';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { signupStripProfile } from '~/components/events/signupRowMmr';
import { staffCanPlace } from '~/components/events/useStaffPlacement';
import { SecondaryButton } from '~/components/ui/buttons';
import { Skeleton } from '~/components/ui/skeleton';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import {
  EventStripRankBadges,
  eventStripRankLabels,
} from '~/components/user/UserEventStrip';
import type { ConductMemberLookup } from '~/features/conduct';
import type { ActiveRestriction } from '~/features/rsvp-restrictions';
import { useContextGameType } from '~/hooks/useGameType';
import { useResolvedUsers } from '~/hooks/useResolvedUsers';
import { extractApiError } from '~/lib/apiError';
import { getLogger } from '~/lib/logger';

import { AwaitingSortPanel } from './AwaitingSortPanel';
import type { BoardRowPlace } from './BoardRow';
import type { BoardRows, BoardSeatActions } from './boardTypes';
import { FillTierGroup } from './FillTierGroup';
import { GrantSeatDialog, grantCandidates } from './GrantSeatDialog';
import { HoldSeatDialog } from './HoldSeatDialog';
import { OutOfRangePanel } from './OutOfRangePanel';
import {
  defaultPlace,
  defaultPlaceOptions,
  placeDisabledHint,
  type BoardRowContext,
  type PlaceHandler,
  type PlaceOptionsFn,
} from './placeOptions';
import { PriorityRail } from './PriorityRail';
import { ReleaseSeatDialog } from './ReleaseSeatDialog';
import { hasPrioritySeats, joinEntries, rosterHeading } from './rosterBoard';
import { RosterColumn } from './RosterColumn';
import { seatName, type SeatLike } from './seats';
import { useRosterBoard } from './useRosterBoard';
import { useRosterSeatMutations } from './useRosterSeats';

const log = getLogger('RosterBoard');

type GrantTarget = { seat: SeatLike; initialSignupId?: number };

function useBoardSeats(
  event: EventType,
  view: RosterView | undefined,
  signups: EventSignupType[],
  canChange: boolean,
) {
  const mutations = useRosterSeatMutations(event.id);
  const [grant, setGrant] = useState<GrantTarget | null>(null);
  const [releaseSeat, setReleaseSeat] = useState<SeatLike | null>(null);
  const [holdRoster, setHoldRoster] = useState<RosterListView | null>(null);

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
  const maybeAllowed = useMemo(
    () =>
      new Map(
        (event.rosters ?? []).flatMap((r) =>
          r.seats.map((s) => [s.id, s.maybe_allowed] as const),
        ),
      ),
    [event.rosters],
  );
  const seatedIds = useMemo(
    () =>
      new Set(
        (view?.rosters ?? []).flatMap((r) =>
          [...r.seats, ...r.held].flatMap((s) =>
            s.signup === null ? [] : [s.signup],
          ),
        ),
      ),
    [view],
  );
  const toSeat = useCallback(
    (seat: RosterSeatView): SeatLike => ({
      ...seat,
      maybe_allowed: maybeAllowed.get(seat.id) ?? false,
    }),
    [maybeAllowed],
  );
  const candidates = useMemo(
    () => grantCandidates(signups, userByPk, seatedIds, grant?.seat ?? null),
    [signups, userByPk, seatedIds, grant],
  );

  const fail = (action: string) => (error: unknown) => {
    log.warn('roster seat action failed', { action, eventId: event.id });
    toast.error(extractApiError(error) ?? `Could not ${action}`);
    return false;
  };

  const occupantName = (seat: SeatLike | null): string => {
    const signup = seat?.signup != null ? signupById.get(seat.signup) : null;
    if (!signup) return 'The member';
    return DisplayName(userByPk.get(signup.user) ?? signup);
  };

  const seatActions: BoardSeatActions = {
    canChange,
    cancellingId: mutations.cancelHold.isPending
      ? (mutations.cancelHold.variables ?? null)
      : null,
    occupantOf: (seat) => {
      const signup = seat.signup != null ? signupById.get(seat.signup) : null;
      if (!signup) return null;
      return { signup, user: userByPk.get(signup.user) ?? null };
    },
    onGrant: (seat) => setGrant({ seat: toSeat(seat) }),
    onRelease: (seat) => setReleaseSeat(toSeat(seat)),
    onCancelHold: (seat) =>
      void mutations.cancelHold
        .mutateAsync(seat.id)
        .then(() => toast.success('Hold cancelled'))
        .catch(fail('cancel the hold')),
    onHold: setHoldRoster,
  };

  const openGrant = useCallback(
    (seat: RosterSeatView, _roster: RosterListView, signup: EventSignupType) =>
      setGrant({ seat: toSeat(seat), initialSignupId: signup.id }),
    [toSeat],
  );

  const grantSeat = grant?.seat ?? null;
  const dialogs = (
    <>
      <GrantSeatDialog
        open={grant !== null}
        onOpenChange={(open) => !open && setGrant(null)}
        seat={grantSeat}
        initialSignupId={grant?.initialSignupId}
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
    </>
  );

  return { seatActions, openGrant, dialogs, userByPk };
}

function BoardLoading() {
  return (
    <div
      data-testid="roster-board-loading"
      className="grid gap-4 md:grid-cols-2"
      aria-busy
    >
      {[0, 1].map((i) => (
        <div key={i} className="flex flex-col gap-2">
          <Skeleton className="h-10" />
          <Skeleton className="h-14" />
          <Skeleton className="h-14" />
        </div>
      ))}
    </div>
  );
}

/** The Roster tab: every roster's Main, Waitlist and Priority tracks plus the holding panels. */
export function RosterBoard({
  event,
  signups,
  isAdmin,
  onPlace = defaultPlace,
  placeOptions = defaultPlaceOptions,
  headerActions,
  conductMemberFor,
  restrictionFor,
}: {
  event: EventType;
  /** Every signup of the event; board entries join to them by id. */
  signups: EventSignupType[];
  isAdmin: boolean;
  onPlace?: PlaceHandler;
  placeOptions?: PlaceOptionsFn;
  headerActions?: ReactNode;
  conductMemberFor?: ConductMemberLookup;
  /** Org staff only: a member's active RSVP restriction. */
  restrictionFor?: (userId: number) => ActiveRestriction | undefined;
}) {
  const query = useRosterBoard(event.id);
  const view = query.data;
  const canPlace = staffCanPlace(event.state, event.signup_close_mode);
  const rowActions = useSignupRowActions('board');
  const { recheck, recheckingId } = useSignupRecheck();
  const badgeSources = useMemo(
    () => ({
      isAdmin,
      autoApprove: event.auto_approve,
      conductMemberFor,
      restrictionFor,
    }),
    [isAdmin, event.auto_approve, conductMemberFor, restrictionFor],
  );
  const gameType = useContextGameType();
  const { seatActions, openGrant, dialogs, userByPk } = useBoardSeats(
    event,
    view,
    signups,
    isAdmin && canPlace,
  );

  const joined = useMemo(
    () => (view ? joinEntries(view, signups) : new Map()),
    [view, signups],
  );

  const logged = useRef(new Set<number>());
  useEffect(() => {
    if (!view) return;
    const missing = [
      ...view.rosters.flatMap((r) => [...r.main, ...r.fill]),
      ...view.awaiting_sort,
      ...view.out_of_range,
    ]
      .map((e) => e.signup)
      .filter((id) => !joined.has(id) && !logged.current.has(id));
    if (missing.length === 0) return;
    missing.forEach((id) => logged.current.add(id));
    log.debug('roster entries without a signup row', {
      eventId: event.id,
      signupIds: missing,
    });
  }, [view, joined, event.id]);

  const rows: BoardRows | null = useMemo(() => {
    if (!view) return null;
    return {
      isAdmin,
      signupOf: (entry: RosterEntry) => joined.get(entry.signup),
      extrasFor: (signup: EventSignupType) => {
        const profile = signupStripProfile(
          signup,
          userByPk.get(signup.user),
          event.organization ?? undefined,
          gameType,
        );
        const rank = signup.self_reported_rank;
        const labels = [
          ...eventStripRankLabels(profile, rank),
          ...signupStaffBadgeLabels(signup, badgeSources),
        ];
        if (labels.length === 0) return undefined;
        return {
          labels,
          badges: (
            <>
              <EventStripRankBadges
                dotaProfile={profile}
                selfReportedRank={rank}
              />
              <SignupStaffBadges
                signup={signup}
                sources={badgeSources}
                onRecheck={(id) => void recheck(id)}
                rechecking={recheckingId === signup.id}
                compact
              />
            </>
          ),
        };
      },
      placeFor: (
        entry: RosterEntry,
        context: BoardRowContext,
        rosterKey: string | null,
      ): BoardRowPlace | undefined => {
        if (!isAdmin) return undefined;
        if (
          context !== 'fill' &&
          context !== 'awaiting' &&
          context !== 'out_of_range'
        )
          return undefined;
        const signup = joined.get(entry.signup);
        if (!signup) return undefined;
        const approve = rowActions(signup).find(
          (a) => a.id === 'approve' && !a.disabled,
        );
        const options = placeOptions(signup, entry, view, {
          rosterKey,
          canPlace,
          openGrant,
          approve: approve?.run,
        });
        return {
          options,
          disabledHint: placeDisabledHint(context),
          onPlace,
        };
      },
    };
  }, [
    view,
    joined,
    isAdmin,
    placeOptions,
    canPlace,
    openGrant,
    rowActions,
    onPlace,
    badgeSources,
    recheck,
    recheckingId,
    userByPk,
    event.organization,
    gameType,
  ]);

  if (query.isPending) return <BoardLoading />;
  if (!view || !rows) {
    return (
      <div
        data-testid="roster-board-error"
        role="alert"
        className="flex flex-col items-center gap-3 rounded-lg border border-border bg-base-300 p-6 text-center text-sm"
      >
        <p>Could not load the roster.</p>
        <SecondaryButton
          size="sm"
          data-testid="roster-board-retry"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          Retry
        </SecondaryButton>
      </div>
    );
  }

  return (
    <div data-testid="roster-board" className="flex flex-col gap-6">
      {headerActions && (
        <div className="flex flex-wrap justify-end gap-2">{headerActions}</div>
      )}
      {query.isError && (
        <div
          data-testid="roster-board-stale"
          role="status"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-base-300 px-3 py-2 text-sm text-muted-foreground"
        >
          <span>
            Could not refresh the roster. Showing the last loaded view.
          </span>
          <SecondaryButton
            size="sm"
            data-testid="roster-board-stale-retry"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
          >
            Retry
          </SecondaryButton>
        </div>
      )}
      {view.rosters.map((roster) => {
        const hasPriority = hasPrioritySeats(roster);
        return (
          <section
            key={roster.id}
            data-testid={`roster-${roster.key}`}
            aria-label={roster.name}
            className="grid gap-4 md:grid-cols-2 xl:grid-cols-[1fr_1fr_16rem]"
          >
            <RosterColumn
              roster={roster}
              heading={rosterHeading(roster, view.rosters.length)}
              hasPriority={hasPriority}
              rows={rows}
              seatActions={seatActions}
            />
            <FillTierGroup roster={roster} rows={rows} />
            {hasPriority && (
              <PriorityRail
                roster={roster}
                rows={rows}
                seatActions={seatActions}
              />
            )}
          </section>
        );
      })}
      {(view.awaiting_sort.length > 0 || view.out_of_range.length > 0) && (
        <div className="grid gap-4 md:grid-cols-2">
          <AwaitingSortPanel entries={view.awaiting_sort} rows={rows} />
          <OutOfRangePanel entries={view.out_of_range} rows={rows} />
        </div>
      )}
      {dialogs}
    </div>
  );
}
