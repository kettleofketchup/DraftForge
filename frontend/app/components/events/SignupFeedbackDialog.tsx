import { SecondaryButton } from '~/components/ui/buttons';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog';
import { ScrollArea } from '~/components/ui/scroll-area';

import { SignupReasons } from './SignupReasons';
import type { EligibilityReason, EventStaffUser } from './schemas';

export const REFUSED_TITLE = "We couldn't sign you up";
export const PENDING_TITLE = 'Your RSVP is pending staff approval';

/** Outcome of a signup that skipped the form: refused, or held for staff. */
export function SignupFeedbackDialog({
  open,
  mode,
  reasons,
  host,
  onOpenChange,
  onSignUpMaybe,
  title: titleOverride,
  description: descriptionOverride,
}: {
  open: boolean;
  mode: 'refused' | 'pending';
  reasons: readonly EligibilityReason[];
  host?: EventStaffUser | null;
  onOpenChange: (open: boolean) => void;
  onSignUpMaybe?: () => void;
  /** Replaces the default heading, e.g. for a member signed up by someone else. */
  title?: string;
  description?: string;
}) {
  const title =
    titleOverride ?? (mode === 'refused' ? REFUSED_TITLE : PENDING_TITLE);
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        data-testid="signup-feedback-dialog"
        data-mode={mode}
        className="max-w-[calc(100%-2rem)] sm:max-w-md"
      >
        <DialogHeader>
          <DialogTitle role={mode === 'refused' ? 'alert' : undefined}>
            {title}
          </DialogTitle>
          <DialogDescription>
            {descriptionOverride ??
              (mode === 'refused'
                ? 'Fix the items below, then try again.'
                : 'Staff will review your RSVP. These are the items they will check.')}
          </DialogDescription>
        </DialogHeader>
        <ScrollArea
          className="-m-1 max-h-[60vh]"
          viewportProps={{ className: 'p-1 pr-5 scroll-gutter' }}
        >
          <SignupReasons
            reasons={reasons}
            host={host}
            onSignUpMaybe={onSignUpMaybe}
          />
        </ScrollArea>
        <DialogFooter>
          <SecondaryButton
            data-testid="signup-feedback-done"
            onClick={() => onOpenChange(false)}
          >
            Done
          </SecondaryButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
