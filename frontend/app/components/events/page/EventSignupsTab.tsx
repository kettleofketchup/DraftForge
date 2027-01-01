import { UserPlus, Users } from 'lucide-react';
import {
  Fragment,
  useCallback,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { toast } from 'sonner';
import type { AddMemberPayload } from '~/components/api/api';
import { isStaffReasonRequiredError } from '~/components/api/overridesAPI';
import { EventStateBadge } from '~/components/events';
import { PendingReasonsBadge } from '~/components/events/PendingReasonsBadge';
import { SignupFriendIdBadge } from '~/components/events/SignupFriendIdBadge';
import { SignupInLineSince } from '~/components/events/SignupInLineSince';
import type { EventRosterOut } from '~/components/events/rosters.generated';
import { RosterSeatChip } from '~/components/events/rosters/RosterSeatChip';
import { RosterSeatsPanel } from '~/components/events/rosters/RosterSeatsPanel';
import { seatsBySignup } from '~/components/events/rosters/seats';
import type {
  EventSignupType,
  EventType,
  SignupCloseMode,
} from '~/components/events/schemas';
import { staffReasonMode } from '~/components/events/staffReasonPolicy';
import { staffCanPlace } from '~/components/events/useStaffPlacement';
import {
  heldPlacement,
  MAYBE_HINT,
  orderWaitlist,
  tierHint,
  WAITLIST_HOLD_HINTS,
  WAITLIST_HOLD_LABELS,
  type WaitlistRow,
} from '~/components/events/waitlistOrder';
import { Badge } from '~/components/ui/badge';
import { PrimaryButton } from '~/components/ui/buttons';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { AddUserModal } from '~/components/user/AddUserModal';
import type { UserType } from '~/components/user/types';
import { ConductBadge, type ConductMemberLookup } from '~/features/conduct';
import {
  RsvpRestrictionBadge,
  type ActiveRestriction,
} from '~/features/rsvp-restrictions';
import { useResolvedUsers } from '~/hooks/useResolvedUsers';
import { extractApiError } from '~/lib/apiError';

import {
  useSignupActionsContext,
  useSignupRowActions,
} from './SignupActionsProvider';
import { SignupRow } from './SignupRow';
import type { SignupRowSurface } from './signupRowActions';

function HintBadge({
  hint,
  variant = 'outline',
  testId,
  children,
}: {
  hint: string;
  variant?: 'outline' | 'secondary';
  testId: string;
  children: ReactNode;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge variant={variant} tabIndex={0} data-testid={testId}>
          {children}
        </Badge>
      </TooltipTrigger>
      <TooltipContent className="max-w-64">{hint}</TooltipContent>
    </Tooltip>
  );
}

/** Signups tab showing participants and admin actions */
export function EventSignupsTab({
  signups,
  surface,
  isAdmin,
  eventId,
  orgId,
  hasDiscordServer,
  state,
  signupCloseMode,
  autoApprove = true,
  conductMemberFor,
  restrictionFor,
  eventTimezone,
  rosters,
  seatRosters,
  allSignups,
}: {
  /** Which per-tab action gates apply to these rows. */
  surface: SignupRowSurface;
  /** Set on the Waitlist tab: orders rows like the Discord post, grouped per roster. */
  rosters?: EventRosterOut[];
  /** Set on the Signups tab: marks seat occupants and shows staff the seat board. */
  seatRosters?: EventRosterOut[];
  /** Every signup of the event, for the seat board's Grant picker. */
  allSignups?: EventSignupType[];
  conductMemberFor?: ConductMemberLookup;
  /** Org staff only: a member's active RSVP restriction. */
  restrictionFor?: (userId: number) => ActiveRestriction | undefined;
  eventTimezone?: string;
  signups: EventSignupType[];
  autoApprove?: boolean;
  isAdmin: boolean;
  eventId?: number;
  orgId?: number;
  hasDiscordServer?: boolean;
  state: EventType['state'];
  signupCloseMode?: SignupCloseMode;
}) {
  const { signupActions, staffAction, placement, event, currentUserId } =
    useSignupActionsContext();
  const staffReasonPolicy = event.staff_reason_policy;
  const rowActions = useSignupRowActions(surface);
  const [addUserOpen, setAddUserOpen] = useState(false);
  const { collect } = staffAction;

  const userPks = useMemo(() => signups.map((s) => s.user), [signups]);
  const resolvedUsers = useResolvedUsers(userPks);
  const userMap = useMemo(
    () => new Map(resolvedUsers.map((u) => [u.pk, u])),
    [resolvedUsers],
  );

  const signupUserPks = useMemo(
    () => new Set(signups.map((s) => s.user)),
    [signups],
  );
  const entityContext = useMemo(() => ({ orgId }), [orgId]);
  const rows: WaitlistRow[] = useMemo(
    () =>
      rosters === undefined
        ? signups.map((signup) => ({
            signup,
            rank: null,
            tier: null,
            hold: heldPlacement(signup),
            maybe: false,
            heading: null,
          }))
        : orderWaitlist(signups, rosters),
    [signups, rosters],
  );
  const { place } = placement;
  const seatOf = useMemo(() => seatsBySignup(seatRosters), [seatRosters]);
  const hasSpecialSeats = !!seatRosters?.some((r) => r.seats.length > 0);
  const handleAddUser = useCallback(
    async (payload: AddMemberPayload): Promise<UserType> => {
      // The modal's Discord tab can hand back a discord_id with no user_id, and
      // adminAddSignup takes a site-user pk only; the throw surfaces as a toast.
      if (payload.user_id == null) {
        throw new Error(
          'Select a site user — adding a Discord member directly is not supported here yet.',
        );
      }
      const userId = payload.user_id;
      const collectReason = async (forceRequired = false) => {
        const reason = await collect('admin_add', {
          userId,
          forceRequired,
          title: 'Add user to event',
        });
        if (reason === null)
          throw new Error('Not added: a reason is required.');
        return reason;
      };
      let reason: string | undefined;
      if (
        staffReasonMode(staffReasonPolicy, 'admin_add', {
          isSelf: userId === currentUserId,
        }) === 'required'
      ) {
        reason = await collectReason();
      }
      const add = () => place(userId, reason);
      let resp;
      try {
        resp = await add();
      } catch (error) {
        if (!isStaffReasonRequiredError(error)) throw error;
        reason = await collectReason(true);
        resp = await add();
      }
      // AddUserModal reads `.pk` off this to track optimistic adds — the signup
      // itself has no pk, so hand back the user it embeds.
      const added = resp.user_data;
      return added
        ? {
            ...added,
            // The signup serializer nulls these; UserType models them as optional.
            positions: added.positions ?? undefined,
            avatarUrl: added.avatarUrl ?? undefined,
          }
        : { pk: payload.user_id, username: null };
    },
    [place, collect, staffReasonPolicy, currentUserId],
  );
  const { mutateAsync: recheck } = signupActions.recheck;
  const handleRecheck = useCallback(
    async (signupId: number) => {
      try {
        const updated = await recheck({ id: signupId });
        const count = updated.eligibility_reasons?.length ?? 0;
        toast.success(
          count
            ? `Re-checked: ${count} unmet rule${count === 1 ? '' : 's'}. The status is unchanged.`
            : 'Re-checked: no unmet rules. Approve when ready.',
        );
      } catch (error) {
        toast.error(extractApiError(error) ?? 'Could not re-check this signup');
      }
    },
    [recheck],
  );
  const checkIsAdded = useCallback(
    (user: UserType) => (user.pk != null ? signupUserPks.has(user.pk) : false),
    [signupUserPks],
  );

  return (
    <div className="space-y-3">
      {isAdmin && eventId != null && seatRosters && hasSpecialSeats && (
        <RosterSeatsPanel
          eventId={eventId}
          rosters={seatRosters}
          signups={allSignups ?? signups}
          canChange={staffCanPlace(state, signupCloseMode)}
        />
      )}
      {isAdmin && eventId && staffCanPlace(state, signupCloseMode) && (
        <div className="flex flex-wrap justify-end gap-2">
          {seatRosters !== undefined && !hasSpecialSeats && (
            <RosterSeatsPanel
              eventId={eventId}
              rosters={seatRosters}
              signups={allSignups ?? signups}
              canChange
            />
          )}
          <PrimaryButton
            size="sm"
            onClick={() => setAddUserOpen(true)}
            data-testid="admin-add-signup-btn"
          >
            <UserPlus className="h-4 w-4 mr-1" />
            Add User
          </PrimaryButton>
          {addUserOpen && (
            <AddUserModal
              open={addUserOpen}
              onOpenChange={setAddUserOpen}
              title="Add User to Event"
              entityContext={entityContext}
              onAdd={handleAddUser}
              isAdded={checkIsAdded}
              hasDiscordServer={!!hasDiscordServer}
            />
          )}
        </div>
      )}
      {signups.length === 0 && (
        <div className="flex flex-col items-center justify-center py-12 text-muted-foreground">
          <Users className="w-12 h-12 mb-3 opacity-50" />
          <p>No signups yet</p>
        </div>
      )}
      <div className="space-y-1.5">
        {rows.map(({ signup, rank, tier, hold, maybe, heading }, index) => {
          const user = userMap.get(signup.user);
          const position =
            rosters !== undefined
              ? rank
              : hold
                ? null
                : (signup.waitlist_position ?? index + 1);
          const withHeading = (row: ReactNode) =>
            heading ? (
              <Fragment key={signup.id}>
                <h3
                  className="pt-3 text-sm font-semibold text-muted-foreground"
                  data-testid="waitlist-group-heading"
                >
                  {heading}
                </h3>
                {row}
              </Fragment>
            ) : (
              row
            );
          const status = (
            <>
              {maybe && (
                <HintBadge
                  hint={MAYBE_HINT}
                  testId={`signup-maybe-${signup.id}`}
                >
                  Maybe
                </HintBadge>
              )}
              <span className="inline-flex items-center gap-2">
                {position != null && (
                  <span
                    className="text-xs font-mono text-muted-foreground"
                    data-testid={`signup-rank-${signup.id}`}
                  >
                    #{position}
                  </span>
                )}
                {hold && (
                  <HintBadge
                    hint={WAITLIST_HOLD_HINTS[hold]}
                    testId={`signup-placement-hold-${signup.id}`}
                  >
                    {WAITLIST_HOLD_LABELS[hold]}
                  </HintBadge>
                )}
                {seatOf.has(signup.id) && (
                  <RosterSeatChip seat={seatOf.get(signup.id)!} />
                )}
                {tier != null && (
                  <HintBadge
                    hint={tierHint(tier)}
                    variant="secondary"
                    testId={`signup-tier-${signup.id}`}
                  >
                    Tier {tier}
                  </HintBadge>
                )}
                <EventStateBadge state={signup.status} />
              </span>
              <SignupInLineSince
                signup={signup}
                eventTimezone={eventTimezone}
              />
              <ConductBadge member={conductMemberFor?.(signup.user)} />
              <RsvpRestrictionBadge
                restriction={restrictionFor?.(signup.user)}
              />
              {isAdmin && <SignupFriendIdBadge signup={signup} />}
              {isAdmin && (
                <PendingReasonsBadge
                  signup={signup}
                  autoApprove={autoApprove}
                  onRecheck={() => void handleRecheck(signup.id)}
                  rechecking={
                    signupActions.recheck.isPending &&
                    signupActions.recheck.variables?.id === signup.id
                  }
                />
              )}
            </>
          );

          return withHeading(
            <SignupRow
              key={signup.id}
              signup={signup}
              user={user}
              actions={rowActions(signup)}
              status={status}
              orgId={orgId}
            />,
          );
        })}
      </div>
    </div>
  );
}
