import { describe, expect, it, vi } from 'vitest';

import { HELD_APPROVE_HINT } from '~/components/events/page/signupRowActions';

import {
  defaultPlace,
  defaultPlaceOptions,
  placeDisabledHint,
  type PlaceOption,
} from '../placeOptions';
import {
  makeEntry,
  makeRoster,
  makeSeat,
  makeSignup,
  makeView,
} from './rosterBoardFixtures';

function ctx(overrides: Partial<Parameters<typeof defaultPlaceOptions>[3]>) {
  return {
    rosterKey: 'upper',
    canPlace: true,
    openGrant: vi.fn(),
    approve: vi.fn(),
    ...overrides,
  };
}

describe('defaultPlaceOptions', () => {
  it('offers the open captain seat and Approve on a fill row', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    const view = makeView({
      rosters: [
        makeRoster({
          open_seats: 2,
          seats: [
            makeSeat({ kind: 'captain' }),
            makeSeat({ kind: 'reserved', signup: 42 }),
            makeSeat({ kind: 'held' }),
          ],
        }),
      ],
    });
    const labels = defaultPlaceOptions(
      makeSignup(entry),
      entry,
      view,
      ctx({}),
    ).map((o) => o.label);
    expect(labels).toEqual(['Grant seat: Captain', 'Approve']);
  });

  it('offers nothing on a full roster without seats', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    const view = makeView({ rosters: [makeRoster({ open_seats: 0 })] });
    expect(
      defaultPlaceOptions(makeSignup(entry), entry, view, ctx({})),
    ).toEqual([]);
    expect(placeDisabledHint('fill')).toBe('No open seat on this roster.');
  });

  it('treats an unlimited roster as open', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    const view = makeView({
      rosters: [makeRoster({ capacity: null, open_seats: null })],
    });
    const labels = defaultPlaceOptions(
      makeSignup(entry),
      entry,
      view,
      ctx({}),
    ).map((o) => o.label);
    expect(labels).toContain('Approve');
  });

  it('lists every roster open seat on a held row and never Approve', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    const view = makeView({
      rosters: [
        makeRoster({ key: 'upper', name: 'Upper', open_seats: 3 }),
        makeRoster({
          key: 'lower',
          name: 'Lower',
          open_seats: 3,
          seats: [makeSeat({ kind: 'priority', label: 'Sponsor' })],
        }),
      ],
    });
    const labels = defaultPlaceOptions(
      makeSignup(entry),
      entry,
      view,
      ctx({ rosterKey: null }),
    ).map((o) => o.label);
    expect(labels).toEqual(['Grant seat: Lower · Sponsor']);
    expect(labels).not.toContain('Approve');
  });

  it('offers no grant when staff cannot place', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    const view = makeView({
      rosters: [
        makeRoster({ open_seats: 0, seats: [makeSeat({ kind: 'captain' })] }),
      ],
    });
    expect(
      defaultPlaceOptions(
        makeSignup(entry),
        entry,
        view,
        ctx({ canPlace: false }),
      ),
    ).toEqual([]);
  });

  it('runs openGrant with the seat, roster and row signup', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    const signup = makeSignup(entry);
    const seat = makeSeat({ kind: 'reserved', label: 'Sub' });
    const roster = makeRoster({ open_seats: 0, seats: [seat] });
    const c = ctx({});
    const [option] = defaultPlaceOptions(
      signup,
      entry,
      makeView({ rosters: [roster] }),
      c,
    );
    option.run();
    expect(c.openGrant).toHaveBeenCalledWith(seat, roster, signup);
  });

  it('runs approve from the Approve option', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    const c = ctx({});
    const [option] = defaultPlaceOptions(
      makeSignup(entry),
      entry,
      makeView({ rosters: [makeRoster({ open_seats: 1 })] }),
      c,
    );
    option.run();
    expect(c.approve).toHaveBeenCalledOnce();
  });
});

describe('defaultPlaceOptions without approve', () => {
  it('omits Approve when the row has no enabled approve action', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    expect(
      defaultPlaceOptions(
        makeSignup(entry),
        entry,
        makeView({ rosters: [makeRoster({ open_seats: 1 })] }),
        ctx({ approve: undefined }),
      ),
    ).toEqual([]);
  });
});

describe('placeDisabledHint', () => {
  it('appends the held approve hint per hold kind', () => {
    const awaiting = placeDisabledHint('awaiting');
    const out = placeDisabledHint('out_of_range');
    expect(awaiting.startsWith('Placing on a roster arrives')).toBe(true);
    expect(awaiting.endsWith(HELD_APPROVE_HINT.awaiting_sort)).toBe(true);
    expect(out.endsWith(HELD_APPROVE_HINT.out_of_range)).toBe(true);
    expect(awaiting).not.toContain('[object');
    expect(out).not.toContain('[object');
  });
});

describe('defaultPlace', () => {
  const entry = makeEntry();
  const signup = makeSignup(entry);
  const option = (): PlaceOption => ({ id: 'x', label: 'X', run: vi.fn() });

  it('runs a single option', () => {
    const only = option();
    defaultPlace(signup, entry, [only]);
    expect(only.run).toHaveBeenCalledOnce();
  });

  it('runs nothing with several options', () => {
    const a = option();
    const b = option();
    defaultPlace(signup, entry, [a, b]);
    expect(a.run).not.toHaveBeenCalled();
    expect(b.run).not.toHaveBeenCalled();
  });
});
