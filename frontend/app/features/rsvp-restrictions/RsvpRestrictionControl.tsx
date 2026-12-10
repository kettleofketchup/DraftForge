import { CalendarX2 } from 'lucide-react';
import { useState } from 'react';
import { SecondaryButton } from '~/components/ui/buttons';
import { FastTooltip } from '~/components/ui/tooltip';
import type { UserRef } from '~/lib/userDisplayName';
import { RsvpRestrictionBadge } from './RsvpRestrictionBadge';
import { RsvpRestrictionDialog } from './RsvpRestrictionDialog';
import { useRsvpRestrictionLookup } from './queries';

/** Org-staff badge plus the button that opens the restriction dialog. */
export function RsvpRestrictionControl({
  orgId,
  user,
}: {
  orgId: number;
  user: UserRef & { pk: number };
}) {
  const [open, setOpen] = useState(false);
  const restrictionFor = useRsvpRestrictionLookup(orgId, true);
  const restriction = restrictionFor(user.pk);
  return (
    <>
      <RsvpRestrictionBadge restriction={restriction} />
      <FastTooltip content="RSVP restriction">
        <SecondaryButton
          size="icon"
          className="rounded-full"
          onClick={() => setOpen(true)}
          data-testid={`rsvp-restriction-open-${user.pk}`}
        >
          <CalendarX2 className="size-4" />
          <span className="sr-only">RSVP restriction</span>
        </SecondaryButton>
      </FastTooltip>
      {open && (
        <RsvpRestrictionDialog
          orgId={orgId}
          user={user}
          open={open}
          onOpenChange={setOpen}
        />
      )}
    </>
  );
}
