import type { EventSignupType } from '~/components/events/schemas';

export type WaitlistHold = 'awaiting_sort' | 'out_of_range';

export const WAITLIST_HOLD_LABELS: Record<WaitlistHold, string> = {
  awaiting_sort: 'Awaiting roster',
  out_of_range: 'Outside skill range',
};

export const WAITLIST_HOLD_HINTS: Record<WaitlistHold, string> = {
  awaiting_sort:
    'Fits more than one roster. Waits here until staff pick one; not moved up automatically.',
  out_of_range:
    "Outside every roster's skill range. Only staff can give them a seat.",
};

export const MAYBE_HINT: string =
  "Said Maybe: not sure they can make it, but wants to play. This is what they told us, not where they're placed.";

const HOLDS: WaitlistHold[] = ['awaiting_sort', 'out_of_range'];

export function heldPlacement(signup: EventSignupType): WaitlistHold | null {
  return HOLDS.find((hold) => hold === signup.placement) ?? null;
}
