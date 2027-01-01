import { HELD_APPROVE_HINT } from '~/components/events/page/signupRowActions';
import type {
  RosterEntry,
  RosterListView,
  RosterSeatView,
  RosterView,
} from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';

import { seatName } from './seats';

export type BoardRowContext =
  | 'main'
  | 'priority'
  | 'fill'
  | 'awaiting'
  | 'out_of_range';

export type PlaceOption = { id: string; label: string; run: () => void };

/** The only call the Sort / Place button makes. */
export type PlaceHandler = (
  signup: EventSignupType,
  entry: RosterEntry,
  options: PlaceOption[],
) => void;

export type PlaceOptionsContext = {
  /** The row's roster; null on awaiting-sort and out-of-range rows. */
  rosterKey: string | null;
  canPlace: boolean;
  openGrant: (
    seat: RosterSeatView,
    roster: RosterListView,
    signup: EventSignupType,
  ) => void;
  /** Present only when the row's Approve action is enabled. */
  approve?: () => void;
};

export type PlaceOptionsFn = (
  signup: EventSignupType,
  entry: RosterEntry,
  view: RosterView,
  ctx: PlaceOptionsContext,
) => PlaceOption[];

const GRANTABLE: ReadonlySet<RosterSeatView['kind']> = new Set([
  'reserved',
  'captain',
  'priority',
]);

export const defaultPlace: PlaceHandler = (_signup, _entry, options) => {
  if (options.length === 1) options[0].run();
};

export const defaultPlaceOptions: PlaceOptionsFn = (
  signup,
  _entry,
  view,
  ctx,
) => {
  const held = ctx.rosterKey === null;
  const rosters = held
    ? view.rosters
    : view.rosters.filter((r) => r.key === ctx.rosterKey);
  const options: PlaceOption[] = [];
  if (ctx.canPlace) {
    for (const roster of rosters) {
      for (const seat of roster.seats) {
        if (seat.signup !== null || !GRANTABLE.has(seat.kind)) continue;
        const name = seatName(seat);
        options.push({
          id: `grant-${seat.id}`,
          label: `Grant seat: ${held ? `${roster.name} · ${name}` : name}`,
          run: () => ctx.openGrant(seat, roster, signup),
        });
      }
    }
  }
  const roster = rosters[0];
  if (
    ctx.approve &&
    !held &&
    roster &&
    (roster.open_seats === null || roster.open_seats > 0)
  ) {
    options.push({ id: 'approve', label: 'Approve', run: ctx.approve });
  }
  return options;
};

const PLACEMENT_PENDING = 'Placing on a roster arrives with staff placement.';

export function placeDisabledHint(
  context: 'awaiting' | 'out_of_range' | 'fill',
): string {
  if (context === 'fill') return 'No open seat on this roster.';
  const hold = context === 'awaiting' ? 'awaiting_sort' : 'out_of_range';
  return `${PLACEMENT_PENDING} ${HELD_APPROVE_HINT[hold]}`;
}
