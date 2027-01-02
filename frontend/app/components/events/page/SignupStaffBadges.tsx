import { useCallback } from 'react';
import { toast } from 'sonner';
import {
  PendingReasonsBadge,
  pendingReasonsLabel,
} from '~/components/events/PendingReasonsBadge';
import type { EventSignupType } from '~/components/events/schemas';
import {
  SignupFriendIdBadge,
  signupFriendIdLabel,
} from '~/components/events/SignupFriendIdBadge';
import {
  ConductBadge,
  conductBadgeLabels,
  type ConductMemberLookup,
} from '~/features/conduct';
import {
  RsvpRestrictionBadge,
  type ActiveRestriction,
} from '~/features/rsvp-restrictions';
import { extractApiError } from '~/lib/apiError';

import { useSignupActionsContext } from './SignupActionsProvider';

const RESTRICTED_LABEL = 'RSVP restricted';
const COMPACT_HOLD = 'h-5 min-w-0 px-1.5 py-0';

export type SignupStaffBadgeSources = {
  isAdmin: boolean;
  autoApprove: boolean;
  conductMemberFor?: ConductMemberLookup;
  /** Org staff only: a member's active RSVP restriction. */
  restrictionFor?: (userId: number) => ActiveRestriction | undefined;
};

/** Re-checks a held signup's stored reasons and toasts the outcome. */
export function useSignupRecheck() {
  const { signupActions } = useSignupActionsContext();
  const { mutateAsync, isPending, variables } = signupActions.recheck;
  const recheck = useCallback(
    async (signupId: number) => {
      try {
        const updated = await mutateAsync({ id: signupId });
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
    [mutateAsync],
  );
  return { recheck, recheckingId: isPending ? (variables?.id ?? null) : null };
}

/** Text of `SignupStaffBadges`, for row tooltips that stand in for them. */
export function signupStaffBadgeLabels(
  signup: EventSignupType,
  sources: SignupStaffBadgeSources,
): string[] {
  const labels = [
    ...conductBadgeLabels(sources.conductMemberFor?.(signup.user)),
    sources.restrictionFor?.(signup.user) ? RESTRICTED_LABEL : null,
  ];
  if (sources.isAdmin) {
    labels.push(
      signupFriendIdLabel(signup),
      pendingReasonsLabel(signup, sources.autoApprove),
    );
  }
  return labels.filter((l): l is string => l !== null);
}

/** Conduct, RSVP restriction, Friend ID and held-reason badges of one signup. */
export function SignupStaffBadges({
  signup,
  sources,
  onRecheck,
  rechecking,
  compact = false,
}: {
  signup: EventSignupType;
  sources: SignupStaffBadgeSources;
  onRecheck: (signupId: number) => void;
  rechecking: boolean;
  /** One badge-height line that never wraps, for fixed-height rows. */
  compact?: boolean;
}) {
  return (
    <>
      <ConductBadge
        member={sources.conductMemberFor?.(signup.user)}
        className={compact ? 'shrink-0 flex-nowrap' : undefined}
      />
      <RsvpRestrictionBadge
        restriction={sources.restrictionFor?.(signup.user)}
        className={compact ? 'shrink-0' : undefined}
      />
      {sources.isAdmin && <SignupFriendIdBadge signup={signup} />}
      {sources.isAdmin && (
        <PendingReasonsBadge
          signup={signup}
          autoApprove={sources.autoApprove}
          onRecheck={() => onRecheck(signup.id)}
          rechecking={rechecking}
          className={compact ? COMPACT_HOLD : undefined}
        />
      )}
    </>
  );
}
