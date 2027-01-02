import { useQueryClient } from '@tanstack/react-query';
import {
  ArrowDownToLine,
  ArrowLeftRight,
  CheckCircle2,
  KeyRound,
  ListOrdered,
  RotateCcw,
  Undo2,
  UserCheck,
  UserPlus,
  Users,
  UserX,
} from 'lucide-react';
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
import { MmrApprovalModal } from '~/components/events/MmrApprovalModal';
import { OverrideWarningDialog } from '~/components/events/OverrideWarningDialog';
import { PendingReasonsBadge } from '~/components/events/PendingReasonsBadge';
import { SignupFriendIdBadge } from '~/components/events/SignupFriendIdBadge';
import {
  historySubjectFor,
  SignupHistoryButton,
} from '~/components/events/SignupHistorySheet';
import { SignupInLineSince } from '~/components/events/SignupInLineSince';
import { StaffReasonDialog } from '~/components/events/StaffReasonDialog';
import { TransferSpotDialog } from '~/components/events/TransferSpotDialog';
import type { EventRosterOut } from '~/components/events/rosters.generated';
import { RosterSeatChip } from '~/components/events/rosters/RosterSeatChip';
import { RosterSeatsPanel } from '~/components/events/rosters/RosterSeatsPanel';
import { SortSignupDialog } from '~/components/events/rosters/SortSignupDialog';
import { seatsBySignup } from '~/components/events/rosters/seats';
import type {
  EventSignupType,
  EventType,
  HistorySubject,
  SignupCloseMode,
  StaffReasonPolicy,
} from '~/components/events/schemas';
import {
  canRestoreSignup,
  canVoidWithdrawal,
  isRemovedSignup,
} from '~/components/events/signupPartitions';
import { signupRowMmr } from '~/components/events/signupRowMmr';
import { staffReasonMode } from '~/components/events/staffReasonPolicy';
import { useApproveOverride } from '~/components/events/useApproveOverride';
import { usePlaceSignup } from '~/components/events/usePlaceSignup';
import { useSignupOverride } from '~/components/events/useSignupOverride';
import { useStaffAction } from '~/components/events/useStaffAction';
import {
  staffCanPlace,
  useStaffPlacement,
} from '~/components/events/useStaffPlacement';
import {
  heldPlacement,
  MAYBE_HINT,
  orderWaitlist,
  tierHint,
  WAITLIST_HOLD_HINTS,
  WAITLIST_HOLD_LABELS,
  type WaitlistHold,
  type WaitlistRow,
} from '~/components/events/waitlistOrder';
import { orgUsersQueryKey } from '~/components/organization/hooks/useOrgUsersQuery';
import type { OrganizationType } from '~/components/organization/schemas';
import { Badge } from '~/components/ui/badge';
import {
  DestructiveButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import type { DotaProfileData } from '~/components/user';
import { UserEventStrip } from '~/components/user';
import { AddUserModal } from '~/components/user/AddUserModal';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import { ConductBadge, type ConductMemberLookup } from '~/features/conduct';
import {
  RsvpRestrictionBadge,
  type ActiveRestriction,
} from '~/features/rsvp-restrictions';
import {
  FriendIdDialog,
  needsFriendId,
  useSetSignupFriendId,
} from '~/features/signup-friend-id';
import { useSignupActionMutations } from '~/hooks/useEvent';
import { useContextGameType } from '~/hooks/useGameType';
import { useResolvedUsers } from '~/hooks/useResolvedUsers';
import { extractApiError } from '~/lib/apiError';
import { cn } from '~/lib/utils';

interface SpotTransferContext {
  event: EventType;
  signups: EventSignupType[];
}

const HELD_APPROVE_HINT: Record<WaitlistHold, string> = {
  awaiting_sort:
    'Fits more than one roster. Place them on a roster before approving.',
  out_of_range:
    "Outside every roster's skill range. Place them on a roster before approving.",
};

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

/** Every pill on a signup row (MMR, seat, status, hold) shares one height. */
const ROW_BADGES = '[&_[data-slot=badge]]:h-5 [&_[data-slot=badge]]:py-0';

/** Signups tab showing participants and admin actions */
export function EventSignupsTab({
  signups,
  isAdmin,
  signupActions,
  eventId,
  orgId,
  hasDiscordServer,
  state,
  signupCloseMode,
  autoApprove = true,
  conductMemberFor,
  restrictionFor,
  onShowHistory,
  eventTimezone,
  currentUserId,
  staffReasonPolicy,
  organization,
  spotTransfer,
  rosters,
  seatRosters,
  allSignups,
}: {
  /** Set on the Waitlist tab: orders rows like the Discord post, grouped per roster. */
  rosters?: EventRosterOut[];
  /** Set on the Signups tab: marks seat occupants and shows staff the seat board. */
  seatRosters?: EventRosterOut[];
  /** Every signup of the event, for the seat board's Grant picker. */
  allSignups?: EventSignupType[];
  organization?: OrganizationType | null;
  spotTransfer?: SpotTransferContext;
  currentUserId: number | undefined;
  staffReasonPolicy: StaffReasonPolicy | undefined;
  conductMemberFor?: ConductMemberLookup;
  /** Org staff only: a member's active RSVP restriction. */
  restrictionFor?: (userId: number) => ActiveRestriction | undefined;
  onShowHistory?: (user: HistorySubject) => void;
  eventTimezone?: string;
  signups: EventSignupType[];
  autoApprove?: boolean;
  isAdmin: boolean;
  signupActions: ReturnType<typeof useSignupActionMutations>;
  eventId?: number;
  orgId?: number;
  hasDiscordServer?: boolean;
  state: EventType['state'];
  signupCloseMode?: SignupCloseMode;
}) {
  const [approvalSignup, setApprovalSignup] = useState<EventSignupType | null>(
    null,
  );
  const liveApprovalSignup = approvalSignup
    ? (signups.find((s) => s.id === approvalSignup.id) ?? approvalSignup)
    : null;
  const [removeSignup, setRemoveSignup] = useState<{
    signup: EventSignupType;
    name: string;
  } | null>(null);
  const [addUserOpen, setAddUserOpen] = useState(false);
  const [friendIdSignup, setFriendIdSignup] = useState<EventSignupType | null>(
    null,
  );
  const setFriendId = useSetSignupFriendId(eventId ?? 0, orgId);
  const staffAction = useStaffAction({
    policy: staffReasonPolicy,
    currentUserId,
  });
  const { run, collect, dialogProps } = staffAction;
  const signupOverride = useSignupOverride(signupActions);
  const [transferSignup, setTransferSignup] = useState<EventSignupType | null>(
    null,
  );
  const [transferDialogOpen, setTransferDialogOpen] = useState(false);
  const reasonMode = (
    action: Parameters<typeof staffReasonMode>[1],
    signup: EventSignupType | null,
  ) =>
    staffReasonMode(staffReasonPolicy, action, {
      fromStatus: signup?.status,
      isSelf: signup?.user === currentUserId,
    });
  const queryClient = useQueryClient();
  const gameType = useContextGameType();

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
  const { mutateAsync: adminAdd } = signupActions.adminAdd;
  const placement = useStaffPlacement(adminAdd);
  const { mutateAsync: approveSignup } = signupActions.approve;
  const approveOverride = useApproveOverride(approveSignup);
  const placeSignup = usePlaceSignup(signupActions.place.mutateAsync);
  const [sortSignup, setSortSignup] = useState<EventSignupType | null>(null);
  const liveSortSignup = sortSignup
    ? (signups.find((s) => s.id === sortSignup.id) ?? sortSignup)
    : null;
  const canSort = isAdmin && !!rosters && staffCanPlace(state, signupCloseMode);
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
          organization={organization}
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
          // "Waitlist" fires the server's `demote` mutation
          // (approved/rsvp → waitlisted); named so the label/mutation gap is explicit.
          const held = hold !== null;
          const handleWaitlist = () =>
            void run('demote', signup, (reason) =>
              signupActions.demote.mutateAsync({
                id: signup.id,
                ...(reason === undefined ? {} : { reason }),
              }),
            );

          const adminActions = isAdmin ? (
            <div className="flex gap-1 [&_button]:min-h-11 sm:[&_button]:min-h-8">
              {(signup.status === 'rsvp' ||
                signup.status === 'pending_approval') && (
                <>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <SecondaryButton
                        color="green"
                        size="sm"
                        data-testid={`approve-signup-${signup.id}`}
                        onClick={() => setApprovalSignup(signup)}
                        disabled={signupActions.approve.isPending}
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        <span className="hidden lg:inline ml-1">Approve</span>
                      </SecondaryButton>
                    </TooltipTrigger>
                    <TooltipContent className="lg:hidden">
                      Approve
                    </TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <DestructiveButton
                        size="sm"
                        data-testid={`waitlist-signup-${signup.id}`}
                        onClick={handleWaitlist}
                        loading={signupActions.demote.isPending}
                      >
                        <ArrowDownToLine className="h-3.5 w-3.5" />
                        <span className="hidden lg:inline ml-1">Waitlist</span>
                      </DestructiveButton>
                    </TooltipTrigger>
                    <TooltipContent className="lg:hidden">
                      Waitlist
                    </TooltipContent>
                  </Tooltip>
                </>
              )}
              {signup.status === 'approved' && (
                <>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <SecondaryButton
                        color="blue"
                        size="sm"
                        onClick={() =>
                          void run('confirm', signup, (reason) =>
                            signupActions.confirm.mutateAsync({
                              id: signup.id,
                              ...(reason === undefined ? {} : { reason }),
                            }),
                          )
                        }
                        disabled={signupActions.confirm.isPending}
                      >
                        <UserCheck className="h-3.5 w-3.5" />
                        <span className="hidden lg:inline ml-1">Confirm</span>
                      </SecondaryButton>
                    </TooltipTrigger>
                    <TooltipContent className="lg:hidden">
                      Confirm
                    </TooltipContent>
                  </Tooltip>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <DestructiveButton
                        size="sm"
                        data-testid={`waitlist-signup-${signup.id}`}
                        onClick={handleWaitlist}
                        loading={signupActions.demote.isPending}
                      >
                        <ArrowDownToLine className="h-3.5 w-3.5" />
                        <span className="hidden lg:inline ml-1">Waitlist</span>
                      </DestructiveButton>
                    </TooltipTrigger>
                    <TooltipContent className="lg:hidden">
                      Waitlist
                    </TooltipContent>
                  </Tooltip>
                </>
              )}
              {signup.status === 'confirmed' && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <SecondaryButton
                      color="orange"
                      size="sm"
                      onClick={() =>
                        void run('unconfirm', signup, (reason) =>
                          signupActions.unconfirm.mutateAsync({
                            id: signup.id,
                            ...(reason === undefined ? {} : { reason }),
                          }),
                        )
                      }
                      disabled={signupActions.unconfirm.isPending}
                    >
                      <Undo2 className="h-3.5 w-3.5" />
                      <span className="hidden lg:inline ml-1">Unconfirm</span>
                    </SecondaryButton>
                  </TooltipTrigger>
                  <TooltipContent className="lg:hidden">
                    Unconfirm
                  </TooltipContent>
                </Tooltip>
              )}
              {signup.status === 'waitlisted' && !held && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <SecondaryButton
                      color="green"
                      size="sm"
                      data-testid={`approve-signup-${signup.id}`}
                      onClick={() => setApprovalSignup(signup)}
                      disabled={signupActions.approve.isPending}
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      <span className="hidden lg:inline ml-1">Approve</span>
                    </SecondaryButton>
                  </TooltipTrigger>
                  <TooltipContent className="lg:hidden">Approve</TooltipContent>
                </Tooltip>
              )}
              {signup.status === 'waitlisted' && hold && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <span
                      tabIndex={0}
                      className="inline-flex"
                      data-testid={`approve-held-hint-${signup.id}`}
                    >
                      <SecondaryButton
                        color="green"
                        size="sm"
                        data-testid={`approve-signup-${signup.id}`}
                        disabled
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        <span className="hidden lg:inline ml-1">Approve</span>
                      </SecondaryButton>
                    </span>
                  </TooltipTrigger>
                  <TooltipContent>{HELD_APPROVE_HINT[hold]}</TooltipContent>
                </Tooltip>
              )}
              {signup.status === 'waitlisted' && hold && canSort && (
                <SecondaryButton
                  size="sm"
                  data-testid={`sort-signup-${signup.id}`}
                  onClick={() => setSortSignup(signup)}
                  disabled={signupActions.place.isPending}
                >
                  <ListOrdered className="h-3.5 w-3.5" aria-hidden />
                  <span className="ml-1">Sort…</span>
                </SecondaryButton>
              )}
              {canRestoreSignup(signup.status) && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <SecondaryButton
                      size="sm"
                      data-testid="event-restore-btn"
                      onClick={() =>
                        void run('reinstate', signup, (reason) =>
                          signupActions.reinstate.mutateAsync({
                            id: signup.id,
                            ...(reason === undefined ? {} : { reason }),
                          }),
                        )
                      }
                      disabled={signupActions.reinstate.isPending}
                    >
                      <Undo2 className="h-3.5 w-3.5" />
                      <span className="hidden lg:inline ml-1">Restore</span>
                    </SecondaryButton>
                  </TooltipTrigger>
                  <TooltipContent className="lg:hidden">
                    Restore signup
                  </TooltipContent>
                </Tooltip>
              )}
              {canVoidWithdrawal(signup) && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <SecondaryButton
                      size="sm"
                      aria-label="Void withdrawal"
                      data-testid="event-void-withdrawal-btn"
                      onClick={() =>
                        void run(
                          'void_withdrawal',
                          signup,
                          signupOverride.fire(signup.id, DisplayName(signup)),
                          {
                            title: 'Void withdrawal',
                            actionLabel: 'Void withdrawal',
                            errorLabel: 'void withdrawal',
                          },
                        )
                      }
                      disabled={signupActions.voidWithdrawal.isPending}
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      <span className="hidden lg:inline ml-1">
                        Void withdrawal
                      </span>
                    </SecondaryButton>
                  </TooltipTrigger>
                  <TooltipContent>
                    Restore exact place, class and commitment
                  </TooltipContent>
                </Tooltip>
              )}
              {spotTransfer && !isRemovedSignup(signup.status) && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <SecondaryButton
                      size="sm"
                      aria-label="Transfer place"
                      data-testid="signup-transfer-btn"
                      onClick={() => {
                        setTransferSignup(signup);
                        setTransferDialogOpen(true);
                      }}
                      disabled={signupActions.transfer.isPending}
                    >
                      <ArrowLeftRight className="size-3.5" aria-hidden />
                      <span className="hidden lg:inline ml-1">Transfer</span>
                    </SecondaryButton>
                  </TooltipTrigger>
                  <TooltipContent className="lg:hidden">
                    Transfer place
                  </TooltipContent>
                </Tooltip>
              )}
              {onShowHistory && (
                <SignupHistoryButton
                  user={historySubjectFor(signup, user)}
                  onClick={() => onShowHistory(historySubjectFor(signup, user))}
                />
              )}
              {!isRemovedSignup(signup.status) && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <DestructiveButton
                      size="sm"
                      onClick={() => {
                        const name = DisplayName(user ?? signup);
                        setRemoveSignup({ signup, name });
                      }}
                    >
                      <UserX className="h-3.5 w-3.5" />
                      <span className="hidden lg:inline ml-1">Remove</span>
                    </DestructiveButton>
                  </TooltipTrigger>
                  <TooltipContent className="lg:hidden">
                    Remove user
                  </TooltipContent>
                </Tooltip>
              )}
            </div>
          ) : undefined;

          const statusSlot = (
            <div
              className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1"
              data-testid={`event-signup-status-${signup.id}`}
            >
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
              {isAdmin &&
                eventId != null &&
                signup.user !== currentUserId &&
                needsFriendId(signup, autoApprove) && (
                  <SecondaryButton
                    size="sm"
                    data-testid={`signup-set-friend-id-${signup.id}`}
                    onClick={() => setFriendIdSignup(signup)}
                  >
                    <KeyRound className="size-3.5" aria-hidden />
                    Set Friend ID
                  </SecondaryButton>
                )}
            </div>
          );

          if (user) {
            const baseProfile = signup.dota_profile as DotaProfileData | null;
            const orgMmr = signupRowMmr(user, signup, orgId, gameType);
            const stripProfile = baseProfile
              ? { ...baseProfile, mmr: orgMmr }
              : orgMmr != null
                ? ({
                    positions: {
                      pos_1: false,
                      pos_2: false,
                      pos_3: false,
                      pos_4: false,
                      pos_5: false,
                    },
                    rank_status: 'never',
                    rank_medal: null,
                    mmr: orgMmr,
                    rank_screenshot: null,
                    battlecup_screenshot: null,
                    battle_cup_tier: null,
                  } as DotaProfileData)
                : null;
            return withHeading(
              <UserEventStrip
                key={signup.id}
                data-testid={`event-signup-row-${signup.id}`}
                className={ROW_BADGES}
                user={user}
                dotaProfile={stripProfile}
                selfReportedRank={signup.self_reported_rank}
                contextSlot={statusSlot}
                actionSlot={adminActions}
              />,
            );
          }

          // Fallback for signups not yet in cache
          return withHeading(
            <div
              key={signup.id}
              className={cn(
                'flex items-center gap-3 rounded-lg p-2 border border-border/50 bg-muted/25',
                ROW_BADGES,
              )}
            >
              <div className="w-9 h-9 rounded-full bg-muted shrink-0 flex items-center justify-center text-xs text-muted-foreground">
                {(signup.username ?? '?')[0]?.toUpperCase()}
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium truncate">
                  {DisplayName(signup)}
                </p>
              </div>
              {statusSlot}
              {adminActions}
            </div>,
          );
        })}
      </div>
      <MmrApprovalModal
        signup={liveApprovalSignup}
        open={!!approvalSignup}
        onOpenChange={(open) => {
          if (!open) setApprovalSignup(null);
        }}
        reasonMode={reasonMode('approve', liveApprovalSignup)}
        orgId={orgId}
        onApprove={async (signupId, mmr, reason) => {
          if (!liveApprovalSignup) return false;
          const previousMmr = liveApprovalSignup.org_user_mmr ?? null;
          const playerName = DisplayName(liveApprovalSignup);
          const success = await run(
            'approve',
            liveApprovalSignup,
            (r) =>
              approveOverride.approve(
                { id: signupId, mmr, name: playerName },
                r,
              ),
            { reason },
          );
          if (!success) return false;
          setApprovalSignup(null);
          if (orgId) {
            void queryClient.invalidateQueries({
              queryKey: orgUsersQueryKey(orgId),
            });
          }
          if (previousMmr != null && previousMmr !== mmr) {
            const delta = mmr - previousMmr;
            toast.success(
              `Approved ${playerName} — MMR ${previousMmr.toLocaleString()} → ${mmr.toLocaleString()} (${delta > 0 ? '+' : ''}${delta.toLocaleString()})`,
            );
          } else if (previousMmr == null) {
            toast.success(
              `Approved ${playerName} at MMR ${mmr.toLocaleString()}`,
            );
          } else {
            toast.success(
              `Approved ${playerName} (MMR unchanged at ${mmr.toLocaleString()})`,
            );
          }
          return true;
        }}
        isApproving={signupActions.approve.isPending}
        isRejecting={signupActions.reject.isPending}
        onReject={async (signupId) => {
          if (!liveApprovalSignup) return;
          const playerName = DisplayName(liveApprovalSignup);
          if (
            await run('reject', liveApprovalSignup, (reason) =>
              signupActions.reject.mutateAsync({
                id: signupId,
                ...(reason === undefined ? {} : { reason }),
              }),
            )
          ) {
            setApprovalSignup(null);
            toast.success(`Rejected signup for ${playerName}`);
          }
        }}
      />
      <StaffReasonDialog
        key={removeSignup?.signup.id ?? 'remove'}
        open={!!removeSignup}
        onOpenChange={(open) => {
          if (!open) setRemoveSignup(null);
        }}
        title="Remove User"
        description={`Remove ${removeSignup?.name ?? 'this user'} from the event? They will lose their signup position and need to re-sign up.`}
        actionLabel="Remove"
        destructive
        required={
          reasonMode('cancel', removeSignup?.signup ?? null) === 'required'
        }
        submitting={signupActions.cancel.isPending}
        onConfirm={async (reason) => {
          if (!removeSignup) return false;
          const success = await run(
            'cancel',
            removeSignup.signup,
            (r) =>
              signupActions.cancel.mutateAsync({
                id: removeSignup.signup.id,
                reason: r,
              }),
            { reason },
          );
          if (success) setRemoveSignup(null);
          return success;
        }}
      />
      {spotTransfer && transferSignup && (
        <TransferSpotDialog
          open={transferDialogOpen}
          onOpenChange={setTransferDialogOpen}
          signup={
            spotTransfer.signups.find((s) => s.id === transferSignup.id) ??
            transferSignup
          }
          event={spotTransfer.event}
          signups={spotTransfer.signups}
          mode={transferSignup.user === currentUserId ? 'member' : 'staff'}
          orgId={spotTransfer.event.organization}
          transfer={signupActions.transfer}
          staffAction={staffAction}
          signupOverride={signupOverride}
        />
      )}
      <FriendIdDialog
        open={!!friendIdSignup}
        onOpenChange={(open) => {
          if (!open) setFriendIdSignup(null);
        }}
        title="Set Friend ID"
        description={
          friendIdSignup
            ? `Fill in ${DisplayName(userMap.get(friendIdSignup.user) ?? friendIdSignup)}'s Steam Friend ID. It can only be set while they have none.`
            : undefined
        }
        gameType={gameType}
        isSaving={setFriendId.isPending}
        testId="staff-friend-id-dialog"
        onSave={async (steamAccountId) => {
          if (!friendIdSignup) return;
          await setFriendId.mutateAsync({
            signupId: friendIdSignup.id,
            steamAccountId,
          });
          toast.success(
            `Friend ID saved for ${DisplayName(userMap.get(friendIdSignup.user) ?? friendIdSignup)}`,
          );
        }}
      />
      <StaffReasonDialog {...dialogProps} />
      <OverrideWarningDialog
        {...signupOverride.dialogProps}
        organization={organization ?? null}
      />
      <OverrideWarningDialog
        {...placement.dialogProps}
        organization={organization ?? null}
      />
      <OverrideWarningDialog
        {...approveOverride.dialogProps}
        organization={organization ?? null}
      />
      {rosters && liveSortSignup && (
        <SortSignupDialog
          signup={liveSortSignup}
          name={DisplayName(userMap.get(liveSortSignup.user) ?? liveSortSignup)}
          rosters={rosters}
          open
          onOpenChange={(open) => {
            if (!open) setSortSignup(null);
          }}
          place={placeSignup.place}
          reasonMode={reasonMode('place', liveSortSignup)}
        />
      )}
      <OverrideWarningDialog
        {...placeSignup.dialogProps}
        organization={organization ?? null}
      />
    </div>
  );
}
