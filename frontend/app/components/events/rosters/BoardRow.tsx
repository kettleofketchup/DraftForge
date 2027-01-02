import { Clock, CornerDownRight, EllipsisVertical, Lock } from 'lucide-react';
import { useMemo, type ReactNode } from 'react';

import {
  EventStateBadge,
  signupStatusLabel,
} from '~/components/events/EventStateBadge';
import { HintBadge } from '~/components/events/HintBadge';
import {
  useSignupActionsContext,
  useSignupRowActions,
} from '~/components/events/page/SignupActionsProvider';
import {
  ROW_BADGES,
  type SignupRowAction,
} from '~/components/events/page/signupRowActions';
import type { RosterEntry } from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';
import { formatHistoryTime } from '~/components/events/signupHistory';
import {
  historySubjectFor,
  SignupHistoryButton,
} from '~/components/events/SignupHistorySheet';
import {
  MAYBE_HINT,
  WAITLIST_HOLD_HINTS,
  WAITLIST_HOLD_LABELS,
  type WaitlistHold,
} from '~/components/events/waitlistOrder';
import { PlayerPopoverTrigger } from '~/components/player/PlayerPopoverTrigger';
import { Badge } from '~/components/ui/badge';
import { brandBg, SecondaryButton } from '~/components/ui/buttons';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '~/components/ui/dropdown-menu';
import { LazyTooltip } from '~/components/ui/tooltip';
import { DisplayName } from '~/components/user/avatar';
import type { UserType } from '~/components/user/types';
import { UserAvatar } from '~/components/user/UserAvatar';
import { useResolvedUsers } from '~/hooks/useResolvedUsers';
import { cn } from '~/lib/utils';

import { compactAgo } from './boardTime';
import { PlaceButton } from './PlaceButton';
import type {
  BoardRowContext,
  PlaceHandler,
  PlaceOption,
} from './placeOptions';
import { RosterSeatChip } from './RosterSeatChip';
import type { SeatLike } from './seats';

const FORCED_HINT = 'Placed here by a rule override.';

const HOLD_OF: Partial<Record<BoardRowContext, WaitlistHold>> = {
  awaiting: 'awaiting_sort',
  out_of_range: 'out_of_range',
};

const PLACEABLE: ReadonlySet<BoardRowContext> = new Set([
  'fill',
  'awaiting',
  'out_of_range',
]);

function BoardTime({
  iso,
  label,
  icon: Icon,
  eventTimezone,
  testId,
}: {
  iso: string | null | undefined;
  label: string;
  icon: typeof Clock;
  eventTimezone?: string;
  testId: string;
}) {
  if (!iso) {
    return (
      <span data-testid={testId} className="inline-flex items-center gap-1">
        <Icon className="size-3" aria-hidden />
        <span className="sr-only">{label}</span>—
      </span>
    );
  }
  const { full } = formatHistoryTime(iso, eventTimezone);
  return (
    <LazyTooltip content={`${label} ${full}`}>
      <span data-testid={testId} className="inline-flex items-center gap-1">
        <Icon className="size-3" aria-hidden />
        <span className="sr-only">{label}</span>
        <time dateTime={iso}>{compactAgo(iso)}</time>
      </span>
    </LazyTooltip>
  );
}

export type BoardRowPlace = {
  options: PlaceOption[];
  disabledHint: string;
  onPlace: PlaceHandler;
};

function RowMenu({
  signupId,
  actions,
}: {
  signupId: number;
  actions: SignupRowAction[];
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <SecondaryButton
          size="sm"
          aria-label="More actions"
          data-testid={`board-row-menu-${signupId}`}
        >
          <EllipsisVertical className="size-3.5" aria-hidden />
        </SecondaryButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        className={cn(brandBg, 'border-primary/30 min-w-48 max-w-72 p-1.5')}
      >
        {actions.map((action) => {
          const Icon = action.icon;
          return (
            <DropdownMenuItem
              key={action.id}
              data-testid={action.testId}
              aria-label={action.ariaLabel}
              disabled={action.disabled}
              onSelect={action.run}
              className={cn(
                'group min-h-9 cursor-pointer items-start gap-2.5 rounded-md px-3 py-2 text-sm hover:bg-selection/20 focus:bg-selection/20 data-[disabled]:opacity-100',
                action.variant === 'destructive' &&
                  'text-error focus:text-error',
              )}
            >
              <Icon
                className="mt-0.5 size-4 shrink-0 group-data-[disabled]:opacity-50"
                aria-hidden
              />
              <span className="flex min-w-0 flex-col">
                <span className="group-data-[disabled]:opacity-50">
                  {action.label}
                </span>
                {action.hint && (
                  <span
                    className="text-xs text-muted-foreground"
                    data-testid={
                      action.id === 'approve'
                        ? `approve-held-hint-${signupId}`
                        : undefined
                    }
                  >
                    {action.hint}
                  </span>
                )}
              </span>
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** One roster entry as a compact fixed-height row. */
export function BoardRow({
  entry,
  signup,
  context,
  rank,
  isAdmin,
  seat,
  extraBadges,
  extraBadgeLabels,
  place,
}: {
  entry: RosterEntry;
  /** Missing when `/signups/` has not caught up with the roster view. */
  signup?: EventSignupType;
  context: BoardRowContext;
  rank?: number;
  isAdmin: boolean;
  seat?: SeatLike;
  /** MMR, conduct and similar; shown only when the row is wide enough. */
  extraBadges?: ReactNode;
  /** Text of `extraBadges`, kept in the row tooltip when they are clipped. */
  extraBadgeLabels?: string[];
  place?: BoardRowPlace;
}) {
  const { event } = useSignupActionsContext();
  const rowActions = useSignupRowActions('board');
  const id = entry.signup;
  const pks = useMemo(() => [entry.user], [entry.user]);
  const user: UserType | undefined = useResolvedUsers(pks)[0];
  const name = DisplayName(user ?? signup ?? { username: `#${entry.user}` });

  const actions = signup ? rowActions(signup) : [];
  const history = actions.find((a) => a.id === 'history');
  const menuActions = actions.filter((a) => a.id !== 'history');
  const hold = HOLD_OF[context];
  const status = signup?.status ?? entry.status;
  const maybe = entry.commitment === 'maybe';
  const signedUpAt =
    context === 'awaiting'
      ? (signup?.first_signed_up_at ?? entry.signed_up_at)
      : entry.signed_up_at;

  const title = [
    name,
    hold && WAITLIST_HOLD_LABELS[hold],
    rank != null && `#${rank}`,
    signupStatusLabel(status),
    maybe && 'Maybe',
    entry.forced && 'Forced',
    entry.placement_locked && 'Staff placed',
    ...(extraBadgeLabels ?? []),
    signedUpAt &&
      `Signed up ${formatHistoryTime(signedUpAt, event.timezone).full}`,
    entry.placed_at &&
      `Placed ${formatHistoryTime(entry.placed_at, event.timezone).full}`,
  ]
    .filter(Boolean)
    .join(' · ');

  const avatar = user ? (
    <UserAvatar user={user} size="md" className="shrink-0" />
  ) : (
    <UserAvatar fallbackName={name} size="md" className="shrink-0" />
  );
  const nameNode = (
    <span className="block truncate text-sm font-medium leading-tight">
      {name}
    </span>
  );

  return (
    <div
      data-testid={`board-row-${id}`}
      title={title}
      className={cn(
        '@container h-14 rounded-lg border border-border/50 bg-muted/25 px-2',
        ROW_BADGES,
      )}
    >
      <div
        data-testid={`event-signup-row-${id}`}
        className="flex h-full min-w-0 items-center gap-2"
      >
        {user ? (
          <PlayerPopoverTrigger player={user} className="shrink-0">
            {avatar}
          </PlayerPopoverTrigger>
        ) : (
          avatar
        )}
        <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5">
          {user ? (
            <PlayerPopoverTrigger player={user} className="min-w-0">
              {nameNode}
            </PlayerPopoverTrigger>
          ) : (
            nameNode
          )}
          <div
            data-testid={`event-signup-status-${id}`}
            className="flex h-5 flex-nowrap items-center gap-1 overflow-hidden"
          >
            {hold && (
              <HintBadge
                hint={WAITLIST_HOLD_HINTS[hold]}
                testId={`signup-placement-hold-${id}`}
              >
                {WAITLIST_HOLD_LABELS[hold]}
              </HintBadge>
            )}
            {rank != null && (
              <span
                className="shrink-0 font-mono text-xs text-muted-foreground"
                data-testid={`signup-rank-${id}`}
              >
                #{rank}
              </span>
            )}
            {seat && <RosterSeatChip seat={seat} className="shrink-0" />}
            {entry.forced && (
              <HintBadge hint={FORCED_HINT} testId={`signup-forced-${id}`}>
                Forced
              </HintBadge>
            )}
            {entry.placement_locked && (
              <Badge
                variant="outline"
                className="shrink-0 gap-1"
                data-testid={`signup-staff-placed-${id}`}
              >
                <Lock className="size-3" aria-hidden />
                Staff placed
              </Badge>
            )}
            {maybe && (
              <HintBadge hint={MAYBE_HINT} testId={`signup-maybe-${id}`}>
                Maybe
              </HintBadge>
            )}
            {!hold && <EventStateBadge state={status} className="shrink-0" />}
            {extraBadges && (
              <span className="hidden min-w-0 items-center gap-1 @sm:inline-flex">
                {extraBadges}
              </span>
            )}
          </div>
        </div>
        <div className="hidden shrink-0 flex-col items-end gap-0.5 font-mono text-xs leading-tight text-muted-foreground @xs:flex">
          <BoardTime
            iso={signedUpAt}
            label="Signed up"
            icon={Clock}
            eventTimezone={event.timezone}
            testId={`board-signed-up-at-${id}`}
          />
          <BoardTime
            iso={entry.placed_at}
            label="Placed"
            icon={CornerDownRight}
            eventTimezone={event.timezone}
            testId={`board-placed-at-${id}`}
          />
        </div>
        {signup && (history || isAdmin) && (
          <div className="flex shrink-0 items-center gap-1">
            {history && (
              <SignupHistoryButton
                user={historySubjectFor(signup, user)}
                onClick={history.run}
              />
            )}
            {isAdmin && place && PLACEABLE.has(context) && (
              <PlaceButton
                signup={signup}
                entry={entry}
                options={place.options}
                disabledHint={place.disabledHint}
                onPlace={place.onPlace}
              />
            )}
            {isAdmin && menuActions.length > 0 && (
              <RowMenu signupId={id} actions={menuActions} />
            )}
          </div>
        )}
      </div>
    </div>
  );
}
