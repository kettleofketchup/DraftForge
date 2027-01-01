import {
  ArrowDownToLine,
  ArrowLeftRight,
  CheckCircle2,
  History,
  KeyRound,
  RotateCcw,
  Undo2,
  UserCheck,
  UserX,
  type LucideIcon,
} from 'lucide-react';

import type { EventSignupType } from '~/components/events/schemas';
import {
  canRestoreSignup,
  canVoidWithdrawal,
  isRemovedSignup,
} from '~/components/events/signupPartitions';
import {
  heldPlacement,
  type WaitlistHold,
} from '~/components/events/waitlistOrder';
import { needsFriendId } from '~/features/signup-friend-id';
import type { useSignupActionMutations } from '~/hooks/useEvent';

export const HELD_APPROVE_HINT: Record<WaitlistHold, string> = {
  awaiting_sort:
    'Fits more than one roster. Place them on a roster before approving.',
  out_of_range:
    "Outside every roster's skill range. Place them on a roster before approving.",
};

/** Every pill on a signup row (MMR, seat, status, hold) shares one height. */
export const ROW_BADGES =
  '[&_[data-slot=badge]]:h-5 [&_[data-slot=badge]]:py-0';

export type SignupRowActionId =
  | 'approve'
  | 'confirm'
  | 'unconfirm'
  | 'demote'
  | 'restore'
  | 'void'
  | 'transfer'
  | 'history'
  | 'remove'
  | 'friend-id'
  | 'recheck';

export type SignupRowAction = {
  id: SignupRowActionId;
  label: string;
  icon: LucideIcon;
  testId: string;
  disabled: boolean;
  hint?: string;
  variant: 'primary' | 'secondary' | 'destructive';
  color?: 'green' | 'blue' | 'orange';
  loading?: boolean;
  tooltip?: string;
  tooltipAlways?: boolean;
  ariaLabel?: string;
  run: () => void;
};

export type SignupRowSurface = 'board' | 'maybe' | 'removed';

type SignupHandler = (signup: EventSignupType) => void;

export type SignupDialogOpeners = {
  approve: SignupHandler;
  remove: SignupHandler;
  transfer: SignupHandler;
  friendId: SignupHandler;
  history: SignupHandler;
};

export type SignupDirectActions = {
  demote: SignupHandler;
  confirm: SignupHandler;
  unconfirm: SignupHandler;
  restore: SignupHandler;
  voidWithdrawal: SignupHandler;
};

export type SignupRowActionContext = {
  isAdmin: boolean;
  surface: SignupRowSurface;
  currentUserId: number | undefined;
  autoApprove: boolean;
  canTransfer: boolean;
  canShowHistory: boolean;
  signupActions: ReturnType<typeof useSignupActionMutations>;
  open: SignupDialogOpeners;
  act: SignupDirectActions;
};

export function signupRowActions(
  signup: EventSignupType,
  ctx: SignupRowActionContext,
): SignupRowAction[] {
  if (!ctx.isAdmin) return [];
  const { signupActions: m, open, act, surface } = ctx;
  const id = signup.id;
  const actions: SignupRowAction[] = [];
  const approve = (hint?: string): SignupRowAction => ({
    id: 'approve',
    label: 'Approve',
    icon: CheckCircle2,
    testId: `approve-signup-${id}`,
    disabled: hint !== undefined || m.approve.isPending,
    ...(hint === undefined ? { tooltip: 'Approve' } : { hint }),
    variant: 'secondary',
    color: 'green',
    run: () => open.approve(signup),
  });
  const demote: SignupRowAction = {
    id: 'demote',
    label: 'Waitlist',
    icon: ArrowDownToLine,
    testId: `waitlist-signup-${id}`,
    disabled: false,
    loading: m.demote.isPending,
    tooltip: 'Waitlist',
    variant: 'destructive',
    run: () => act.demote(signup),
  };

  if (signup.status === 'rsvp' || signup.status === 'pending_approval') {
    actions.push(approve(), demote);
  }
  if (signup.status === 'approved') {
    actions.push(
      {
        id: 'confirm',
        label: 'Confirm',
        icon: UserCheck,
        testId: `signup-confirm-${id}`,
        disabled: m.confirm.isPending,
        tooltip: 'Confirm',
        variant: 'secondary',
        color: 'blue',
        run: () => act.confirm(signup),
      },
      demote,
    );
  }
  if (signup.status === 'confirmed') {
    actions.push({
      id: 'unconfirm',
      label: 'Unconfirm',
      icon: Undo2,
      testId: `signup-unconfirm-${id}`,
      disabled: m.unconfirm.isPending,
      tooltip: 'Unconfirm',
      variant: 'secondary',
      color: 'orange',
      run: () => act.unconfirm(signup),
    });
  }
  if (signup.status === 'waitlisted') {
    const hold = heldPlacement(signup);
    actions.push(approve(hold ? HELD_APPROVE_HINT[hold] : undefined));
  }
  if (canRestoreSignup(signup.status)) {
    actions.push({
      id: 'restore',
      label: 'Restore',
      icon: Undo2,
      testId: 'event-restore-btn',
      disabled: m.reinstate.isPending,
      tooltip: 'Restore signup',
      variant: 'secondary',
      run: () => act.restore(signup),
    });
  }
  if (canVoidWithdrawal(signup)) {
    actions.push({
      id: 'void',
      label: 'Void withdrawal',
      icon: RotateCcw,
      testId: 'event-void-withdrawal-btn',
      disabled: m.voidWithdrawal.isPending,
      tooltip: 'Restore exact place, class and commitment',
      tooltipAlways: true,
      ariaLabel: 'Void withdrawal',
      variant: 'secondary',
      run: () => act.voidWithdrawal(signup),
    });
  }
  if (
    ctx.canTransfer &&
    surface !== 'removed' &&
    !isRemovedSignup(signup.status)
  ) {
    actions.push({
      id: 'transfer',
      label: 'Transfer',
      icon: ArrowLeftRight,
      testId: 'signup-transfer-btn',
      disabled: m.transfer.isPending,
      tooltip: 'Transfer place',
      ariaLabel: 'Transfer place',
      variant: 'secondary',
      run: () => open.transfer(signup),
    });
  }
  if (
    surface === 'board' &&
    signup.user !== ctx.currentUserId &&
    needsFriendId(signup, ctx.autoApprove)
  ) {
    actions.push({
      id: 'friend-id',
      label: 'Set Friend ID',
      icon: KeyRound,
      testId: `signup-set-friend-id-${id}`,
      disabled: false,
      variant: 'secondary',
      run: () => open.friendId(signup),
    });
  }
  if (ctx.canShowHistory) {
    actions.push({
      id: 'history',
      label: 'View history',
      icon: History,
      testId: `signup-history-btn-user-${signup.user}`,
      disabled: false,
      variant: 'secondary',
      run: () => open.history(signup),
    });
  }
  if (!isRemovedSignup(signup.status)) {
    actions.push({
      id: 'remove',
      label: 'Remove',
      icon: UserX,
      testId: `signup-remove-${id}`,
      disabled: false,
      tooltip: 'Remove user',
      variant: 'destructive',
      run: () => open.remove(signup),
    });
  }
  return actions;
}
