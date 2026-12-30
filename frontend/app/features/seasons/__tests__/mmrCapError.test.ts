import { describe, expect, it } from 'vitest';
import { extractMmrCap, mmrCapErrorMessage } from '../mmrCapError';
import type { MmrCapViolationOut } from '../schemas';

const cap = (over: Partial<MmrCapViolationOut>): MmrCapViolationOut => ({
  cap_kind: 'player_max',
  limit: 6500,
  actual: null,
  member_user_id: 41,
  ...over,
});

const names = (id: number) => (id === 41 ? 'Pike' : null);

describe('extractMmrCap', () => {
  it('reads only the mmr_cap sub-object', () => {
    const body = { detail: 'x', code: 'mmr_cap_exceeded', mmr_cap: cap({}) };
    expect(extractMmrCap({ response: { data: body } })).toEqual(cap({}));
  });

  it('returns null when absent, malformed or not an axios error', () => {
    expect(extractMmrCap({ response: { data: { detail: 'x' } } })).toBeNull();
    expect(
      extractMmrCap({ response: { data: { mmr_cap: { cap_kind: 'x' } } } }),
    ).toBeNull();
    expect(extractMmrCap({ response: { data: { mmr_cap: null } } })).toBeNull();
    expect(extractMmrCap(new Error('x'))).toBeNull();
    expect(extractMmrCap(null)).toBeNull();
  });
});

describe('mmrCapErrorMessage', () => {
  it('player_max with actual names the member', () => {
    expect(mmrCapErrorMessage(cap({ actual: 6900 }), names)).toBe(
      'Pike has 6900 MMR; the maximum player MMR is 6500.',
    );
  });

  it('player_max with actual falls back to "That player"', () => {
    expect(
      mmrCapErrorMessage(cap({ actual: 6900, member_user_id: 99 }), names),
    ).toBe('That player has 6900 MMR; the maximum player MMR is 6500.');
  });

  it('player_max without actual', () => {
    expect(mmrCapErrorMessage(cap({}))).toBe(
      'That player is above the maximum player MMR of 6500.',
    );
  });

  it('team_total with actual', () => {
    expect(
      mmrCapErrorMessage(
        cap({ cap_kind: 'team_total', limit: 25000, actual: 25400 }),
      ),
    ).toBe('Team MMR would be 25400, over the cap of 25000 by 400.');
  });

  it('team_total without actual', () => {
    expect(
      mmrCapErrorMessage(cap({ cap_kind: 'team_total', limit: 25000 })),
    ).toBe('This would put the team over its MMR total cap of 25000.');
  });
});
