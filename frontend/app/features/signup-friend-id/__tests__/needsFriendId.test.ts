import { describe, expect, it } from 'vitest';
import { needsFriendId } from '../needsFriendId';

describe('needsFriendId', () => {
  const missing = ['steam_id_missing'];

  it('is true for a pending signup missing a Friend ID', () => {
    expect(
      needsFriendId(
        { status: 'pending_approval', unmet_requirements: missing },
        true,
      ),
    ).toBe(true);
  });

  it('counts an RSVP as held only on manual-approval events', () => {
    const rsvp = { status: 'rsvp', unmet_requirements: missing };
    expect(needsFriendId(rsvp, false)).toBe(true);
    expect(needsFriendId(rsvp, true)).toBe(false);
  });

  it('is false for other reasons or seated signups', () => {
    expect(
      needsFriendId(
        { status: 'pending_approval', unmet_requirements: ['mmr_unverified'] },
        true,
      ),
    ).toBe(false);
    expect(
      needsFriendId({ status: 'approved', unmet_requirements: missing }, true),
    ).toBe(false);
    expect(needsFriendId({ status: 'pending_approval' }, true)).toBe(false);
  });
});
