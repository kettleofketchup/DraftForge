import { describe, expect, it } from 'vitest';

import {
  boardCounts,
  groupFillByTier,
  joinEntries,
  mainEntries,
  mainSeatTiles,
  priorityGroups,
  rosterCapacityLabel,
  rosterHeading,
} from '../rosterBoard';
import {
  makeEntry,
  makeRoster,
  makeSeat,
  makeSignup,
  makeView,
} from './rosterBoardFixtures';

describe('groupFillByTier', () => {
  it('hides headings when every row is tier 0', () => {
    const fill = [
      makeEntry({ fill_tier: 0 }),
      makeEntry({ fill_tier: 0 }),
      makeEntry({ fill_tier: 0 }),
    ];
    const { showHeadings, tiers } = groupFillByTier(fill);
    expect(showHeadings).toBe(false);
    expect(tiers).toHaveLength(1);
    expect(tiers[0].entries.map((e) => e.rank)).toEqual([1, 2, 3]);
  });

  it('groups by tier with ranks across tiers in server order', () => {
    const fill = [0, 0, 1, 2].map((t) => makeEntry({ fill_tier: t }));
    const { showHeadings, tiers } = groupFillByTier(fill);
    expect(showHeadings).toBe(true);
    expect(tiers.map((t) => t.tier)).toEqual([0, 1, 2]);
    expect(tiers[2].entries[0].rank).toBe(4);
    expect(tiers[2].entries[0].entry).toBe(fill[3]);
  });

  it('treats a null tier as 0', () => {
    const fill = [makeEntry({ fill_tier: null }), makeEntry({ fill_tier: 0 })];
    const { showHeadings, tiers } = groupFillByTier(fill);
    expect(showHeadings).toBe(false);
    expect(tiers).toEqual([
      {
        tier: 0,
        entries: [
          { entry: fill[0], rank: 1 },
          { entry: fill[1], rank: 2 },
        ],
      },
    ]);
  });

  it('returns no tiers for an empty fill', () => {
    expect(groupFillByTier([])).toEqual({ showHeadings: false, tiers: [] });
  });
});

describe('priorityGroups', () => {
  it('groups by role with names and colours in first-seen order', () => {
    const occupant = makeEntry({
      seat_kind: 'priority',
      in_special_seat: true,
    });
    const roster = makeRoster({
      main: [makeEntry(), occupant],
      seats: [
        makeSeat({ kind: 'reserved', label: 'Sponsor' }),
        makeSeat({
          kind: 'priority',
          role_id: '111111111111111111',
          role_name: 'Support',
          role_color: 0x00ff00,
          signup: occupant.signup,
        }),
        makeSeat({
          kind: 'priority',
          role_id: '222222222222222222',
          role_name: 'Carry',
          role_color: 0xff0000,
        }),
        makeSeat({
          kind: 'priority',
          role_id: '111111111111111111',
          role_name: 'Support',
          role_color: 0x00ff00,
        }),
      ],
    });
    const groups = priorityGroups(roster);
    expect(groups.map((g) => g.heading)).toEqual(['Support', 'Carry']);
    expect(groups.map((g) => g.color)).toEqual([0x00ff00, 0xff0000]);
    expect(groups[0].seats).toHaveLength(2);
    expect(groups[0].entries).toEqual([occupant]);
    expect(groups[1].entries).toEqual([]);
  });

  it('numbers headings when role names and labels are blank', () => {
    const roster = makeRoster({
      seats: [
        makeSeat({ kind: 'priority', role_id: '111111111111111111' }),
        makeSeat({ kind: 'priority', role_id: '222222222222222222' }),
      ],
    });
    expect(priorityGroups(roster).map((g) => g.heading)).toEqual([
      'Priority 1',
      'Priority 2',
    ]);
  });

  it('falls back to the seat label before the number', () => {
    const roster = makeRoster({
      seats: [makeSeat({ kind: 'priority', role_id: '1', label: 'Lower' })],
    });
    expect(priorityGroups(roster)[0].heading).toBe('Lower');
  });

  it('never gives two groups the same heading', () => {
    const roster = makeRoster({
      seats: [
        makeSeat({ kind: 'priority', role_id: '1', label: 'Upper' }),
        makeSeat({ kind: 'priority', role_id: '2', label: 'Upper' }),
      ],
    });
    expect(priorityGroups(roster).map((g) => g.heading)).toEqual([
      'Upper',
      'Priority 2',
    ]);
  });

  it('puts blank-role seats in one none group', () => {
    const occupant = makeEntry({
      seat_kind: 'priority',
      in_special_seat: true,
    });
    const roster = makeRoster({
      main: [occupant],
      seats: [
        makeSeat({ kind: 'priority', signup: occupant.signup }),
        makeSeat({ kind: 'priority' }),
      ],
    });
    const groups = priorityGroups(roster);
    expect(groups).toHaveLength(1);
    expect(groups[0].groupKey).toBe('none');
    expect(groups[0].heading).toBe('Priority 1');
    expect(groups[0].seats).toHaveLength(2);
    expect(groups[0].entries).toEqual([occupant]);
  });

  it('returns nothing without priority seats', () => {
    const roster = makeRoster({ seats: [makeSeat({ kind: 'reserved' })] });
    expect(priorityGroups(roster)).toEqual([]);
  });
});

describe('mainEntries and mainSeatTiles', () => {
  const occupant = makeEntry({ seat_kind: 'priority', in_special_seat: true });
  const plain = makeEntry();
  const reserved = makeSeat({ kind: 'reserved' });
  const priority = makeSeat({ kind: 'priority', signup: occupant.signup });
  const roster = makeRoster({
    main: [plain, occupant],
    seats: [reserved, priority],
  });

  it('excludes priority occupants only with a priority rail', () => {
    expect(mainEntries(roster, true)).toEqual([plain]);
    expect(mainEntries(roster, false)).toEqual([plain, occupant]);
  });

  it('excludes priority tiles only with a priority rail', () => {
    expect(mainSeatTiles(roster, true)).toEqual([reserved]);
    expect(mainSeatTiles(roster, false)).toEqual([reserved, priority]);
  });
});

describe('joinEntries', () => {
  it('maps every present signup and skips a missing one', () => {
    const a = makeEntry();
    const b = makeEntry({ fill_tier: 0 });
    const c = makeEntry();
    const d = makeEntry();
    const view = makeView({
      rosters: [makeRoster({ main: [a], fill: [b] })],
      awaiting_sort: [c],
      out_of_range: [d],
    });
    const stray = makeSignup(makeEntry());
    const joined = joinEntries(view, [
      makeSignup(a),
      makeSignup(b),
      makeSignup(c),
      stray,
    ]);
    expect([...joined.keys()].sort()).toEqual(
      [a.signup, b.signup, c.signup].sort(),
    );
    expect(joined.get(d.signup)).toBeUndefined();
    expect(joined.has(stray.id)).toBe(false);
  });
});

describe('boardCounts', () => {
  it('sums every person once across rosters and holding lists', () => {
    const occupant = makeEntry({
      seat_kind: 'priority',
      in_special_seat: true,
    });
    const view = makeView({
      rosters: [
        makeRoster({
          key: 'upper',
          main: [makeEntry(), occupant],
          fill: [makeEntry({ fill_tier: 0 })],
          seats: [makeSeat({ kind: 'priority', signup: occupant.signup })],
        }),
        makeRoster({
          key: 'lower',
          name: 'Lower',
          main: [makeEntry()],
          fill: [makeEntry({ fill_tier: 0 }), makeEntry({ fill_tier: 1 })],
        }),
      ],
      awaiting_sort: [makeEntry()],
      out_of_range: [makeEntry()],
    });
    expect(boardCounts(view)).toEqual({
      total: 8,
      perRoster: { upper: { main: 2, fill: 1 }, lower: { main: 1, fill: 2 } },
      awaiting: 1,
      outOfRange: 1,
    });
  });
});

describe('rosterHeading', () => {
  it('reads Sign Ups for a single roster', () => {
    expect(rosterHeading(makeRoster({ name: 'Upper' }), 1)).toBe('Sign Ups');
  });

  it('uses roster names when there are several', () => {
    expect(rosterHeading(makeRoster({ name: 'Upper' }), 2)).toBe('Upper');
    expect(rosterHeading(makeRoster({ name: 'Lower' }), 2)).toBe('Lower');
  });
});

describe('rosterCapacityLabel', () => {
  it('shows seated, capacity and open seats', () => {
    const roster = makeRoster({ capacity: 10, open_seats: 2 });
    expect(rosterCapacityLabel(roster, 7)).toBe('7/10 · 2 open');
  });

  it('shows unlimited without a capacity', () => {
    const roster = makeRoster({ capacity: null, open_seats: null });
    expect(rosterCapacityLabel(roster, 7)).toBe('7 · unlimited');
  });
});
