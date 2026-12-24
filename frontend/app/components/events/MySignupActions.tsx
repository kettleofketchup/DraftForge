import {
  ArrowLeftRight,
  CheckCircle2,
  HelpCircle,
  KeyRound,
  XCircle,
} from 'lucide-react';
import {
  DestructiveButton,
  PrimaryButton,
  SecondaryButton,
} from '~/components/ui/buttons';
import { needsFriendId } from '~/features/signup-friend-id/needsFriendId';
import { EventStateBadge } from './EventStateBadge';
import type { EventSignupType } from './schemas';
import { SignupStatus } from './schemas';
import { isRemovedSignup, isWaitingMaybe } from './signupPartitions';
import { describeUnmet } from './unmetRequirements';

export type SignupIntent = 'rsvp' | 'tentative';

export interface MySignupActionsProps {
  mySignup: EventSignupType | undefined;
  signupsOpen: boolean;
  allowUserSignups: boolean;
  signupDisabled: boolean;
  cancelPending: boolean;
  transferOpen: boolean;
  onSignup: (intent: SignupIntent) => void;
  onCancel: () => void;
  onTransfer: () => void;
  /** Opens the Friend ID input for a signup held on a missing Friend ID. */
  onAddFriendId?: () => void;
}

export function MySignupActions({
  mySignup,
  signupsOpen,
  allowUserSignups,
  signupDisabled,
  cancelPending,
  transferOpen,
  onSignup,
  onCancel,
  onTransfer,
  onAddFriendId,
}: MySignupActionsProps) {
  if (mySignup?.status === SignupStatus.DROPPED) {
    return (
      <div
        className="flex items-center gap-2 text-sm text-muted-foreground"
        data-testid="event-dropped-notice"
      >
        <EventStateBadge state={SignupStatus.DROPPED} />
        <span>You were dropped from this event</span>
      </div>
    );
  }

  const pendingNotice = mySignup?.status === SignupStatus.PENDING_APPROVAL && (
    <span
      className="text-sm text-muted-foreground"
      data-testid="event-my-signup-pending"
    >
      {mySignup.unmet_requirements?.length
        ? `Pending approval: ${describeUnmet(mySignup.unmet_requirements)}`
        : 'Pending approval'}
    </span>
  );

  const addFriendIdButton = onAddFriendId &&
    mySignup?.status === SignupStatus.PENDING_APPROVAL &&
    needsFriendId(mySignup, true) && (
      <PrimaryButton
        size="sm"
        onClick={onAddFriendId}
        data-testid="event-add-friend-id-btn"
      >
        <KeyRound className="mr-1.5" aria-hidden />
        Add Steam ID
      </PrimaryButton>
    );

  const transferButton = transferOpen &&
    mySignup &&
    !isRemovedSignup(mySignup.status) && (
      <SecondaryButton
        size="sm"
        onClick={onTransfer}
        data-testid="event-transfer-spot-btn"
      >
        <ArrowLeftRight className="mr-1.5" aria-hidden />
        Give my place
      </SecondaryButton>
    );

  if (!signupsOpen) {
    if (!pendingNotice && !transferButton) return null;
    return (
      <>
        {pendingNotice}
        {addFriendIdButton}
        {transferButton}
      </>
    );
  }

  if (!mySignup && !allowUserSignups) {
    return (
      <span
        className="text-sm text-muted-foreground"
        data-testid="event-signups-managed"
      >
        Sign-ups are managed by organizers.
      </span>
    );
  }

  if (!mySignup) {
    return (
      <>
        <PrimaryButton
          size="sm"
          onClick={() => onSignup('rsvp')}
          disabled={signupDisabled}
          data-testid="event-signup-btn"
        >
          <CheckCircle2 className="h-4 w-4 mr-1.5" />
          I&apos;m in
        </PrimaryButton>
        <SecondaryButton
          size="icon-mobile-sm"
          aria-label="Maybe"
          onClick={() => onSignup('tentative')}
          disabled={signupDisabled}
          data-testid="event-tentative-btn"
        >
          <HelpCircle className="h-4 w-4" />
          <span className="hidden sm:inline">Maybe</span>
        </SecondaryButton>
      </>
    );
  }

  if (isWaitingMaybe(mySignup)) {
    return (
      <>
        {mySignup.status === SignupStatus.WAITLISTED && (
          <span
            className="text-sm text-muted-foreground"
            data-testid="event-my-signup-maybe"
          >
            You said Maybe · on the waitlist
          </span>
        )}
        {allowUserSignups && (
          <PrimaryButton
            size="sm"
            onClick={() => onSignup('rsvp')}
            disabled={signupDisabled}
            data-testid="event-upgrade-rsvp-btn"
          >
            <CheckCircle2 className="h-4 w-4 mr-1.5" />
            I&apos;m in
          </PrimaryButton>
        )}
        {transferButton}
        <DestructiveButton
          size="sm"
          onClick={onCancel}
          loading={cancelPending}
          depth={false}
          data-testid="event-cancel-tentative-btn"
        >
          <XCircle className="h-4 w-4 mr-1.5" />
          Cancel
        </DestructiveButton>
      </>
    );
  }

  return (
    <>
      {pendingNotice}
      {addFriendIdButton}
      {transferButton}
      <DestructiveButton
        size="sm"
        onClick={onCancel}
        loading={cancelPending}
        depth={false}
        data-testid="event-cancel-rsvp-btn"
      >
        <XCircle className="h-4 w-4 mr-1.5" />
        Cancel RSVP
      </DestructiveButton>
    </>
  );
}
