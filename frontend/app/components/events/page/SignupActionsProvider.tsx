import { useQueryClient } from '@tanstack/react-query';
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { toast } from 'sonner';

import { MmrApprovalModal } from '~/components/events/MmrApprovalModal';
import { OverrideWarningDialog } from '~/components/events/OverrideWarningDialog';
import type {
  EventSignupType,
  EventType,
  HistorySubject,
} from '~/components/events/schemas';
import { historySubjectFor } from '~/components/events/SignupHistorySheet';
import { StaffReasonDialog } from '~/components/events/StaffReasonDialog';
import { staffReasonMode } from '~/components/events/staffReasonPolicy';
import { TransferSpotDialog } from '~/components/events/TransferSpotDialog';
import { useSignupOverride } from '~/components/events/useSignupOverride';
import { useStaffAction } from '~/components/events/useStaffAction';
import { useStaffPlacement } from '~/components/events/useStaffPlacement';
import { orgUsersQueryKey } from '~/components/organization/hooks/useOrgUsersQuery';
import type { OrganizationType } from '~/components/organization/schemas';
import { DisplayName } from '~/components/user/avatar';
import {
  FriendIdDialog,
  useSetSignupFriendId,
} from '~/features/signup-friend-id';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { useContextGameType } from '~/hooks/useGameType';
import { useResolvedUsers } from '~/hooks/useResolvedUsers';

import {
  signupRowActions,
  type SignupDialogOpeners,
  type SignupDirectActions,
  type SignupRowAction,
  type SignupRowActionContext,
  type SignupRowSurface,
} from './signupRowActions';

type SignupActions = ReturnType<typeof useSignupActionMutations>;

export interface SpotTransferContext {
  event: EventType;
  signups: EventSignupType[];
}

type SignupActionsContextValue = {
  event: EventType;
  isAdmin: boolean;
  currentUserId: number | undefined;
  signupActions: SignupActions;
  staffAction: ReturnType<typeof useStaffAction>;
  placement: ReturnType<typeof useStaffPlacement>;
  rowContext: Omit<SignupRowActionContext, 'surface'>;
};

const SignupActionsContext = createContext<SignupActionsContextValue | null>(
  null,
);

export function useSignupActionsContext(): SignupActionsContextValue {
  const value = useContext(SignupActionsContext);
  if (!value)
    throw new Error(
      'useSignupActionsContext must be used inside SignupActionsProvider',
    );
  return value;
}

export function useSignupRowActions(
  surface: SignupRowSurface,
): (signup: EventSignupType) => SignupRowAction[] {
  const { rowContext } = useSignupActionsContext();
  return useCallback(
    (signup: EventSignupType) =>
      signupRowActions(signup, { ...rowContext, surface }),
    [rowContext, surface],
  );
}

export function SignupActionsProvider({
  event,
  isAdmin,
  signupActions,
  signups,
  currentUserId,
  organization,
  spotTransfer,
  onShowHistory,
  children,
}: {
  event: EventType;
  isAdmin: boolean;
  signupActions: SignupActions;
  /** Every signup of the event, for live dialog rows. */
  signups: EventSignupType[];
  currentUserId: number | undefined;
  organization?: OrganizationType | null;
  spotTransfer?: SpotTransferContext;
  onShowHistory?: (user: HistorySubject) => void;
  children: ReactNode;
}) {
  const orgId = event.organization ?? undefined;
  const staffReasonPolicy = event.staff_reason_policy;
  const queryClient = useQueryClient();
  const gameType = useContextGameType();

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
  const [friendIdSignup, setFriendIdSignup] = useState<EventSignupType | null>(
    null,
  );
  const [transferSignup, setTransferSignup] = useState<EventSignupType | null>(
    null,
  );
  const [transferDialogOpen, setTransferDialogOpen] = useState(false);

  const setFriendId = useSetSignupFriendId(event.id, orgId);
  const staffAction = useStaffAction({
    policy: staffReasonPolicy,
    currentUserId,
  });
  const { run, dialogProps } = staffAction;
  const signupOverride = useSignupOverride(signupActions);
  const placement = useStaffPlacement(signupActions.adminAdd.mutateAsync);

  const userPks = useMemo(() => signups.map((s) => s.user), [signups]);
  const resolvedUsers = useResolvedUsers(userPks);
  const userMap = useMemo(
    () => new Map(resolvedUsers.map((u) => [u.pk, u])),
    [resolvedUsers],
  );

  const reasonMode = (
    action: Parameters<typeof staffReasonMode>[1],
    signup: EventSignupType | null,
  ) =>
    staffReasonMode(staffReasonPolicy, action, {
      fromStatus: signup?.status,
      isSelf: signup?.user === currentUserId,
    });

  const open = useMemo<SignupDialogOpeners>(
    () => ({
      approve: setApprovalSignup,
      remove: (signup) =>
        setRemoveSignup({
          signup,
          name: DisplayName(userMap.get(signup.user) ?? signup),
        }),
      transfer: (signup) => {
        setTransferSignup(signup);
        setTransferDialogOpen(true);
      },
      friendId: setFriendIdSignup,
      history: (signup) =>
        onShowHistory?.(historySubjectFor(signup, userMap.get(signup.user))),
    }),
    [userMap, onShowHistory],
  );

  const act = useMemo<SignupDirectActions>(() => {
    const withReason =
      (
        action: 'demote' | 'confirm' | 'unconfirm' | 'reinstate',
        mutation: SignupActions['demote'],
      ) =>
      (signup: EventSignupType) =>
        void run(action, signup, (reason) =>
          mutation.mutateAsync({
            id: signup.id,
            ...(reason === undefined ? {} : { reason }),
          }),
        );
    return {
      demote: withReason('demote', signupActions.demote),
      confirm: withReason('confirm', signupActions.confirm),
      unconfirm: withReason('unconfirm', signupActions.unconfirm),
      restore: withReason('reinstate', signupActions.reinstate),
      voidWithdrawal: (signup) =>
        void run(
          'void_withdrawal',
          signup,
          signupOverride.fire(signup.id, DisplayName(signup)),
          {
            title: 'Void withdrawal',
            actionLabel: 'Void withdrawal',
            errorLabel: 'void withdrawal',
          },
        ),
    };
  }, [run, signupActions, signupOverride]);

  const rowContext = useMemo<Omit<SignupRowActionContext, 'surface'>>(
    () => ({
      isAdmin,
      currentUserId,
      autoApprove: event.auto_approve ?? true,
      canTransfer: !!spotTransfer,
      canShowHistory: !!onShowHistory,
      signupActions,
      open,
      act,
    }),
    [
      isAdmin,
      currentUserId,
      event.auto_approve,
      spotTransfer,
      onShowHistory,
      signupActions,
      open,
      act,
    ],
  );

  const value = useMemo<SignupActionsContextValue>(
    () => ({
      event,
      isAdmin,
      currentUserId,
      signupActions,
      staffAction,
      placement,
      rowContext,
    }),
    [
      event,
      isAdmin,
      currentUserId,
      signupActions,
      staffAction,
      placement,
      rowContext,
    ],
  );

  return (
    <SignupActionsContext.Provider value={value}>
      {children}
      <MmrApprovalModal
        signup={liveApprovalSignup}
        open={!!approvalSignup}
        onOpenChange={(next) => {
          if (!next) setApprovalSignup(null);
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
              signupActions.approve.mutateAsync({
                id: signupId,
                mmr,
                reason: r,
              }),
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
        onOpenChange={(next) => {
          if (!next) setRemoveSignup(null);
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
        onOpenChange={(next) => {
          if (!next) setFriendIdSignup(null);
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
    </SignupActionsContext.Provider>
  );
}
