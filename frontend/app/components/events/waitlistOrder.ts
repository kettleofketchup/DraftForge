import type { EventRosterOut } from '~/components/events/rosters.generated';
import { Commitment, type EventSignupType } from '~/components/events/schemas';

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

export const tierHint = (tier: number): string =>
  `${tier} ${tier === 1 ? 'step' : 'steps'} outside the roster's skill range. Waits behind everyone closer to the range.`;

export interface WaitlistRow {
  signup: EventSignupType;
  /** Position in its roster's fill order; null for held rows. */
  rank: number | null;
  tier: number | null;
  hold: WaitlistHold | null;
  /** A Maybe RSVP on the fill list (maybe_placement=fill_list). */
  maybe: boolean;
  /** Heading of the group this row starts, when it starts one. */
  heading: string | null;
}

const HOLDS: WaitlistHold[] = ['awaiting_sort', 'out_of_range'];
const LAST = Number.MAX_SAFE_INTEGER;

export function heldPlacement(signup: EventSignupType): WaitlistHold | null {
  return HOLDS.find((hold) => hold === signup.placement) ?? null;
}

function fillLineCompare(a: EventSignupType, b: EventSignupType): number {
  return (
    (a.fill_tier ?? 0) - (b.fill_tier ?? 0) ||
    (a.line_rank ?? LAST) - (b.line_rank ?? LAST) ||
    (a.signed_up_at ?? '').localeCompare(b.signed_up_at ?? '') ||
    (a.waitlist_position ?? LAST) - (b.waitlist_position ?? LAST) ||
    a.id - b.id
  );
}

/** Waitlist in the Discord post's order: per roster by fill tier then line, held last. */
export function orderWaitlist(
  signups: EventSignupType[],
  rosters: EventRosterOut[] = [],
): WaitlistRow[] {
  const ordered = [...rosters].sort((a, b) => a.order - b.order || a.id - b.id);
  const fill = signups
    .filter((s) => heldPlacement(s) === null)
    .sort(fillLineCompare);
  const groups: { heading: string | null; rows: EventSignupType[] }[] = [];
  if (ordered.length > 1) {
    const first = ordered[0].id;
    const known = new Set(ordered.map((r) => r.id));
    for (const roster of ordered) {
      const rows = fill.filter((s) => (s.roster ?? first) === roster.id);
      if (rows.length) groups.push({ heading: roster.name, rows });
    }
    const stray = fill.filter((s) => !known.has(s.roster ?? first));
    if (stray.length) groups.push({ heading: 'Waitlist', rows: stray });
  } else if (fill.length) {
    groups.push({ heading: null, rows: fill });
  }

  const result: WaitlistRow[] = groups.flatMap(({ heading, rows }) =>
    rows.map((signup, i) => ({
      signup,
      rank: i + 1,
      tier: signup.fill_tier ? signup.fill_tier : null,
      hold: null,
      maybe: signup.commitment === Commitment.MAYBE,
      heading: i === 0 ? heading : null,
    })),
  );
  for (const hold of HOLDS) {
    const rows = signups
      .filter((s) => s.placement === hold)
      .sort(fillLineCompare);
    rows.forEach((signup, i) =>
      result.push({
        signup,
        rank: null,
        tier: null,
        hold,
        maybe: signup.commitment === Commitment.MAYBE,
        heading:
          i === 0 && ordered.length > 1 ? WAITLIST_HOLD_LABELS[hold] : null,
      }),
    );
  }
  return result;
}
