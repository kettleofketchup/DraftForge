import { describe, expect, it } from 'vitest';
import { eventTabOptions, rosterTabCount, showMaybeTab } from '../eventTabs';
import type { EventSignupType } from '../schemas';
import {
  canRestoreSignup,
  canVoidWithdrawal,
  isRemovedSignup,
  isWaitingMaybe,
  partitionSignups,
} from '../signupPartitions';

const SEAT_HOLDING = new Set([
  'rsvp',
  'pending_approval',
  'approved',
  'confirmed',
]);

function signup(
  id: number,
  status: string,
  holds_seat: boolean | undefined = SEAT_HOLDING.has(status),
): EventSignupType {
  const base = { id, status } as unknown as EventSignupType;
  return holds_seat === undefined ? base : { ...base, holds_seat };
}

describe('partitionSignups', () => {
  it('groups every status the way the event page does', () => {
    const rows = [
      signup(1, 'rsvp'),
      signup(2, 'pending_approval'),
      signup(3, 'approved'),
      signup(4, 'confirmed'),
      signup(5, 'tentative'),
      signup(6, 'waitlisted'),
      signup(7, 'cancelled'),
      signup(8, 'rejected'),
      signup(9, 'dropped'),
    ];
    const ids = (list: EventSignupType[]) => list.map((s) => s.id);
    const parts = partitionSignups(rows);
    expect(ids(parts.active)).toEqual([1, 2, 3, 4]);
    expect(ids(parts.tentative)).toEqual([5]);
    expect(ids(parts.waitlisted)).toEqual([6]);
    expect(ids(parts.removed)).toEqual([7, 8, 9]);
  });

  it('keeps tentative and waitlisted out of active', () => {
    const parts = partitionSignups([
      signup(1, 'tentative'),
      signup(2, 'waitlisted'),
    ]);
    expect(parts.active).toEqual([]);
  });

  it('lets holds_seat, not the status, decide active', () => {
    expect(partitionSignups([signup(1, 'rsvp', false)]).active).toEqual([]);
  });

  it('treats a row without holds_seat as not active', () => {
    const bare = { id: 1, status: 'approved' } as unknown as EventSignupType;
    expect(partitionSignups([bare]).active).toEqual([]);
  });

  it('returns empty groups for no signups', () => {
    expect(partitionSignups([])).toEqual({
      active: [],
      tentative: [],
      waitlisted: [],
      removed: [],
    });
  });
});

describe('isRemovedSignup', () => {
  it.each(['dropped', 'cancelled', 'rejected'])('%s is removed', (status) => {
    expect(isRemovedSignup(status)).toBe(true);
  });

  it.each(['rsvp', 'approved', 'confirmed', 'tentative', 'waitlisted'])(
    '%s is not removed',
    (status) => {
      expect(isRemovedSignup(status)).toBe(false);
    },
  );
});

describe('canRestoreSignup', () => {
  it.each(['cancelled', 'rejected'])('%s can be restored', (status) => {
    expect(canRestoreSignup(status)).toBe(true);
  });

  it.each([
    'dropped',
    'rsvp',
    'approved',
    'confirmed',
    'tentative',
    'waitlisted',
  ])('%s has no restore action', (status) => {
    expect(canRestoreSignup(status)).toBe(false);
  });
});

describe('canVoidWithdrawal', () => {
  it.each(['cancelled', 'rejected'])(
    '%s can be voided when the server allows it',
    (status) => {
      expect(canVoidWithdrawal({ status, can_void_withdrawal: true })).toBe(
        true,
      );
    },
  );

  it.each(['cancelled', 'rejected'])(
    '%s cannot be voided when the server refuses or does not say',
    (status) => {
      expect(canVoidWithdrawal({ status, can_void_withdrawal: false })).toBe(
        false,
      );
      expect(canVoidWithdrawal({ status })).toBe(false);
    },
  );

  it.each(['dropped', 'approved', 'waitlisted', 'tentative'])(
    '%s cannot be voided',
    (status) => {
      expect(canVoidWithdrawal({ status, can_void_withdrawal: true })).toBe(
        false,
      );
    },
  );
});

describe('Maybe rows on the fill list', () => {
  const maybe = {
    ...signup(1, 'waitlisted'),
    commitment: 'maybe',
  } as EventSignupType;

  it('lists them on the waitlist, so the Maybe tab stays hidden', () => {
    const parts = partitionSignups([maybe, signup(2, 'approved')]);
    expect(parts.waitlisted).toEqual([maybe]);
    expect(parts.tentative).toEqual([]);
    const values = eventTabOptions(
      false,
      {
        roster: rosterTabCount(undefined, parts),
        tentative: parts.tentative.length,
        removed: parts.removed.length,
      },
      false,
      { showMaybe: showMaybeTab({ maybe_placement: 'fill_list' }) },
    ).map((o) => o.value);
    expect(values).not.toContain('tentative');
    expect(values).toContain('roster');
    expect(rosterTabCount(undefined, parts)).toBe(2);
  });

  it('counts them as waiting Maybes, like tentative rows', () => {
    expect(isWaitingMaybe(maybe)).toBe(true);
    expect(isWaitingMaybe(signup(3, 'tentative'))).toBe(true);
    expect(
      isWaitingMaybe({ ...signup(4, 'waitlisted'), commitment: 'main' }),
    ).toBe(false);
    expect(
      isWaitingMaybe({ ...signup(5, 'approved'), commitment: 'maybe' }),
    ).toBe(false);
  });
});
