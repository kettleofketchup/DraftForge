import { RefreshCw, ShieldAlert } from 'lucide-react';
import { formatRelative } from '~/components/discord/timestamps';
import { SecondaryButton } from '~/components/ui/buttons';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '~/components/ui/popover';
import { cn } from '~/lib/utils';
import type { EventSignupType } from './schemas';
import { signupHoldReason, unmetLabel } from './unmetRequirements';

type HeldSignup = Pick<
  EventSignupType,
  | 'id'
  | 'status'
  | 'unmet_requirements'
  | 'eligibility_reasons'
  | 'eligibility_checked_at'
>;

export function isHeldForApproval(
  signup: Pick<EventSignupType, 'status'>,
  autoApprove: boolean,
): boolean {
  return (
    signup.status === 'pending_approval' ||
    (!autoApprove && signup.status === 'rsvp')
  );
}

function checkedText(checkedAt: string | null | undefined): string | null {
  if (!checkedAt) return null;
  const at = new Date(checkedAt);
  if (Number.isNaN(at.getTime())) return null;
  return `Updated ${formatRelative(at, new Date(), 'en')}`;
}

/** Trigger text of `PendingReasonsBadge`, or null when the signup is not held. */
export function pendingReasonsLabel(
  signup: HeldSignup,
  autoApprove: boolean,
): string | null {
  if (!isHeldForApproval(signup, autoApprove)) return null;
  const summary = signupHoldReason(signup, autoApprove);
  return summary ? `At last check: ${summary}` : 'No unmet rules';
}

/** Staff view of why a signup is held, with a re-check of the stored reasons. */
export function PendingReasonsBadge({
  signup,
  autoApprove,
  onRecheck,
  rechecking,
  className,
}: {
  signup: HeldSignup;
  autoApprove: boolean;
  onRecheck: () => void;
  rechecking: boolean;
  className?: string;
}) {
  const label = pendingReasonsLabel(signup, autoApprove);
  if (label === null) return null;
  const reasons = signup.eligibility_reasons ?? [];
  const checked = checkedText(signup.eligibility_checked_at);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <SecondaryButton
          size="sm"
          className={cn('max-w-full min-w-0 text-xs', className)}
          data-testid={`signup-hold-reason-${signup.id}`}
        >
          <ShieldAlert className="size-3.5 shrink-0" aria-hidden />
          <span className="truncate">{label}</span>
        </SecondaryButton>
      </PopoverTrigger>
      <PopoverContent
        className="w-80 max-w-[calc(100vw-2rem)] space-y-3 text-sm"
        align="end"
        data-testid={`pending-reasons-${signup.id}`}
      >
        <p className="font-semibold">Why this signup is held</p>
        {reasons.length ? (
          <ul className="space-y-2">
            {reasons.map((reason, index) => (
              <li
                key={`${reason.code}-${index}`}
                data-testid={`pending-reason-${signup.id}-${reason.code}`}
              >
                <p className="font-medium text-foreground">
                  {unmetLabel(reason.code, reason.code)}
                </p>
                <p className="text-muted-foreground">{reason.message}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">
            No unmet rules. It is waiting for staff approval.
          </p>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2">
          {checked && (
            <span className="text-xs text-muted-foreground">{checked}</span>
          )}
          <SecondaryButton
            size="sm"
            data-testid={`signup-recheck-${signup.id}`}
            onClick={onRecheck}
            disabled={rechecking}
          >
            <RefreshCw
              className={cn('size-3.5', rechecking && 'animate-spin')}
              aria-hidden
            />
            Re-check
          </SecondaryButton>
        </div>
      </PopoverContent>
    </Popover>
  );
}
