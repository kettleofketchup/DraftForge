import { Badge } from '~/components/ui/badge';
import { cn } from '~/lib/utils';
import { restrictionTitle } from './format';
import type { ActiveRestriction } from './schemas';

/** Staff-only marker that a member's RSVPs are restricted. */
export function RsvpRestrictionBadge({
  restriction,
  className,
}: {
  restriction: Pick<ActiveRestriction, 'expires_at'> | null | undefined;
  className?: string;
}) {
  if (!restriction) return null;
  return (
    <Badge
      variant="outline"
      className={cn(
        'border-warning/30 bg-warning/20 text-warning text-[10px] px-1.5 py-0',
        className,
      )}
      title={restrictionTitle(restriction.expires_at)}
      data-testid="rsvp-restriction-badge"
    >
      RSVP restricted
    </Badge>
  );
}
