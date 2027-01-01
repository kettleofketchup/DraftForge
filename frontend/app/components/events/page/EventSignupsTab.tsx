import { Users } from 'lucide-react';
import { useCallback, useMemo } from 'react';
import { toast } from 'sonner';
import { EventStateBadge } from '~/components/events';
import { PendingReasonsBadge } from '~/components/events/PendingReasonsBadge';
import { SignupFriendIdBadge } from '~/components/events/SignupFriendIdBadge';
import { SignupInLineSince } from '~/components/events/SignupInLineSince';
import type { EventSignupType } from '~/components/events/schemas';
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

/** The Maybe and Removed tabs: a plain list of signup rows with staff actions. */
export function EventSignupsTab({
  signups,
  surface,
  isAdmin,
  autoApprove = true,
  conductMemberFor,
  restrictionFor,
  eventTimezone,
}: {
  /** Which per-tab action gates apply to these rows. */
  surface: 'maybe' | 'removed';
  conductMemberFor?: ConductMemberLookup;
  /** Org staff only: a member's active RSVP restriction. */
  restrictionFor?: (userId: number) => ActiveRestriction | undefined;
  eventTimezone?: string;
  signups: EventSignupType[];
  autoApprove?: boolean;
  isAdmin: boolean;
}) {
  const { signupActions, event } = useSignupActionsContext();
  const rowActions = useSignupRowActions(surface);

  const userPks = useMemo(() => signups.map((s) => s.user), [signups]);
  const resolvedUsers = useResolvedUsers(userPks);
  const userMap = useMemo(
    () => new Map(resolvedUsers.map((u) => [u.pk, u])),
    [resolvedUsers],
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

  return (
    <div className="space-y-3">
      {signups.length === 0 && (
        <div className="flex flex-col items-center justify-center py-12 text-muted-foreground">
          <Users className="w-12 h-12 mb-3 opacity-50" />
          <p>No signups yet</p>
        </div>
      )}
      <div className="space-y-1.5">
        {signups.map((signup, index) => {
          const position = signup.waitlist_position ?? index + 1;
          const status = (
            <>
              <span className="inline-flex items-center gap-2">
                <span
                  className="text-xs font-mono text-muted-foreground"
                  data-testid={`signup-rank-${signup.id}`}
                >
                  #{position}
                </span>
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

          return (
            <SignupRow
              key={signup.id}
              signup={signup}
              user={userMap.get(signup.user)}
              actions={rowActions(signup)}
              status={status}
              orgId={event.organization}
            />
          );
        })}
      </div>
    </div>
  );
}
