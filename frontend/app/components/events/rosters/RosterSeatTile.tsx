import { LogOut, UserPlus, X } from 'lucide-react';
import type { EventSignupType } from '~/components/events/schemas';
import { DestructiveButton, SecondaryButton } from '~/components/ui/buttons';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '~/components/ui/tooltip';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import { UserAvatar } from '~/components/user/UserAvatar';
import { cn } from '~/lib/utils';
import { SEAT_KIND_ICONS, seatName, type SeatLike } from './seats';

export interface SeatOccupant {
  signup: EventSignupType;
  user: UserType | null;
}

/** One special seat on the staff board: who sits in it and what staff can do. */
export function RosterSeatTile({
  seat,
  occupant,
  note,
  canChange,
  cancelling,
  onGrant,
  onRelease,
  onCancelHold,
}: {
  seat: SeatLike;
  occupant: SeatOccupant | null;
  /** Staff-only note on a held seat. */
  note?: string;
  canChange: boolean;
  cancelling: boolean;
  onGrant: () => void;
  onRelease: () => void;
  onCancelHold: () => void;
}) {
  const Icon = SEAT_KIND_ICONS[seat.kind];
  const name = seatName(seat);
  const open = seat.signup == null;
  return (
    <li
      className={cn(
        'flex h-16 items-center gap-3 overflow-hidden rounded-md border px-3',
        open
          ? 'border-dashed border-border bg-base-500/40'
          : 'border-primary/40 bg-primary/10',
      )}
      data-testid={`roster-seat-tile-${seat.id}`}
      data-seat-kind={seat.kind}
      data-seat-open={open}
    >
      {occupant ? (
        <UserAvatar user={occupant.user ?? occupant.signup} size="sm" />
      ) : (
        <span className="grid size-8 shrink-0 place-items-center rounded-full border border-dashed border-muted-foreground/50 text-muted-foreground">
          <Icon className="size-4" aria-hidden />
        </span>
      )}
      <div
        className="flex min-w-0 flex-1 flex-col"
        data-testid={`roster-seat-chip-${seat.id}`}
      >
        <span className="flex min-w-0 items-center gap-1 text-xs font-medium text-muted-foreground">
          <Icon className="size-3.5 shrink-0" aria-hidden />
          <span className="shrink-0">{name}</span>
          {note && (
            <span
              className="min-w-0 truncate font-normal"
              data-testid={`roster-seat-note-${seat.id}`}
              title={note}
            >
              for {note}
            </span>
          )}
        </span>
        {occupant ? (
          <span className="truncate text-sm font-semibold text-foreground">
            {DisplayName(occupant.user ?? occupant.signup)}
          </span>
        ) : (
          <span className="text-sm italic text-muted-foreground">Open</span>
        )}
      </div>
      {canChange && (
        <div className="flex shrink-0 items-center gap-1.5">
          {open ? (
            <SecondaryButton
              size="sm"
              aria-label={`Grant ${name} seat`}
              data-testid={`roster-seat-grant-${seat.id}`}
              onClick={onGrant}
            >
              <UserPlus className="size-3.5" aria-hidden />
              Grant
            </SecondaryButton>
          ) : (
            <SecondaryButton
              size="sm"
              aria-label={`Release ${name} seat`}
              data-testid={`roster-seat-release-${seat.id}`}
              onClick={onRelease}
            >
              <LogOut className="size-3.5" aria-hidden />
              Release
            </SecondaryButton>
          )}
          {seat.kind === 'held' && open && (
            <Tooltip>
              <TooltipTrigger asChild>
                <DestructiveButton
                  size="icon-sm"
                  aria-label="Cancel hold"
                  data-testid={`roster-seat-cancel-${seat.id}`}
                  loading={cancelling}
                  onClick={onCancelHold}
                >
                  <X className="size-4" aria-hidden />
                </DestructiveButton>
              </TooltipTrigger>
              <TooltipContent>Cancel hold</TooltipContent>
            </Tooltip>
          )}
        </div>
      )}
    </li>
  );
}
