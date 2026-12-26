import { describe, expect, it } from 'vitest';

import type { EventRosterOut } from '~/components/events/rosters.generated';
import type { EventSignupType } from '~/components/events/schemas';
import { orderWaitlist } from '~/components/events/waitlistOrder';

function row(
  id: number,
  overrides: Partial<EventSignupType> = {},
): EventSignupType {
  return {
    id,
    status: 'waitlisted',
    placement: 'fill',
    fill_tier: 0,
    roster: null,
    line_rank: id,
    waitlist_position: id,
    signed_up_at: null,
    ...overrides,
  } as unknown as EventSignupType;
}

function roster(id: number, name: string, order: number): EventRosterOut {
  return { id, name, order } as unknown as EventRosterOut;
}

describe('orderWaitlist', () => {
  it('keeps a plain waitlist in line order with ranks', () => {
    const rows = orderWaitlist(
      [row(3), row(1), row(2)],
      [roster(9, 'Main', 0)],
    );
    expect(rows.map((r) => [r.signup.id, r.rank, r.heading])).toEqual([
      [1, 1, null],
      [2, 2, null],
      [3, 3, null],
    ]);
  });

  it('puts higher tiers after tier 0 and held rows last, unranked', () => {
    const rows = orderWaitlist([
      row(1, { placement: 'awaiting_sort', fill_tier: null }),
      row(2, { fill_tier: 1 }),
      row(3, { placement: 'out_of_range', fill_tier: null }),
      row(4),
    ]);
    expect(rows.map((r) => [r.signup.id, r.rank, r.tier, r.hold])).toEqual([
      [4, 1, null, null],
      [2, 2, 1, null],
      [1, null, null, 'awaiting_sort'],
      [3, null, null, 'out_of_range'],
    ]);
  });

  it('flags Maybe rows in the fill order without moving them', () => {
    const rows = orderWaitlist([
      row(1, { commitment: 'maybe' }),
      row(2),
      row(3, { commitment: 'maybe', fill_tier: 1 }),
    ]);
    expect(rows.map((r) => [r.signup.id, r.rank, r.tier, r.maybe])).toEqual([
      [1, 1, null, true],
      [2, 2, null, false],
      [3, 3, 1, true],
    ]);
  });

  it('groups by roster in roster order when there are several', () => {
    const rosters = [roster(20, 'Lower', 1), roster(10, 'Upper', 0)];
    const rows = orderWaitlist(
      [
        row(1, { roster: 20 }),
        row(2, { roster: 10 }),
        row(3, { roster: 20, fill_tier: 1 }),
        row(4, { placement: 'awaiting_sort', fill_tier: null }),
        row(5, { roster: null }),
      ],
      rosters,
    );
    expect(rows.map((r) => [r.signup.id, r.rank, r.heading])).toEqual([
      [2, 1, 'Upper'],
      [5, 2, null],
      [1, 1, 'Lower'],
      [3, 2, null],
      [4, null, 'Awaiting roster'],
    ]);
  });
});
