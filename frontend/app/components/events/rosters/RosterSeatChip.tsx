import { Armchair, Lock } from 'lucide-react';
import type { ReactNode } from 'react';
import { Badge } from '~/components/ui/badge';
import { cn } from '~/lib/utils';
import { seatName, type SeatLike } from './seats';

/** A special seat: its name, and who sits in it (or that it is open). */
export function RosterSeatChip({
  seat,
  occupant,
  className,
}: {
  seat: Pick<SeatLike, 'id' | 'kind' | 'label' | 'signup'>;
  /** The occupant's name; omit on a member's own row. */
  occupant?: ReactNode;
  className?: string;
}) {
  const Icon = seat.kind === 'held' ? Lock : Armchair;
  const empty = seat.signup == null;
  return (
    <Badge
      variant={empty ? 'outline' : 'secondary'}
      className={cn('gap-1', className)}
      data-testid={`roster-seat-chip-${seat.id}`}
      data-seat-kind={seat.kind}
    >
      <Icon className="size-3" aria-hidden />
      <span>{seatName(seat)}</span>
      {occupant !== undefined && (
        <span className={empty ? 'text-muted-foreground' : 'font-medium'}>
          · {empty ? 'Open' : occupant}
        </span>
      )}
    </Badge>
  );
}
