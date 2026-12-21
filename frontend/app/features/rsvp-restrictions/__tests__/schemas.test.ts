import { describe, expect, it } from 'vitest';
import {
  addRestrictionFormSchema,
  MemberRestrictionsSchema,
  RESTRICTION_REASON_MAX,
  toAddBody,
} from '../schemas';

const NOW = new Date('2026-12-10T12:00:00Z');
const schema = addRestrictionFormSchema(() => NOW);

describe('addRestrictionFormSchema', () => {
  it('requires a non-blank reason within the limit', () => {
    expect(schema.safeParse({ reason: '', expires_at: '' }).success).toBe(
      false,
    );
    expect(schema.safeParse({ reason: '   ', expires_at: '' }).success).toBe(
      false,
    );
    expect(
      schema.safeParse({
        reason: 'x'.repeat(RESTRICTION_REASON_MAX + 1),
        expires_at: '',
      }).success,
    ).toBe(false);
    expect(
      schema.safeParse({ reason: 'No-shows', expires_at: '' }).success,
    ).toBe(true);
  });

  it('accepts an empty or future expiry and rejects past or invalid ones', () => {
    const at = (expires_at: string) =>
      schema.safeParse({ reason: 'No-shows', expires_at }).success;
    expect(at('2026-12-24T18:00')).toBe(true);
    expect(at('2026-12-01T18:00')).toBe(false);
    expect(at('not a date')).toBe(false);
  });

  it('sends a trimmed reason and an ISO expiry, or null', () => {
    expect(toAddBody({ reason: '  late  ', expires_at: '' })).toEqual({
      reason: 'late',
      expires_at: null,
    });
    const body = toAddBody({ reason: 'late', expires_at: '2026-12-24T18:00' });
    expect(body.expires_at).toBe(new Date('2026-12-24T18:00').toISOString());
  });
});

describe('MemberRestrictionsSchema', () => {
  it('parses staff history rows', () => {
    const row = {
      id: 1,
      user_id: 9,
      reason: 'late cancels',
      created_at: '2026-12-01T10:00:00Z',
      created_by: { pk: 3, username: 'host', nickname: null, extra: 1 },
      expires_at: null,
      lifted_at: '2026-12-02T10:00:00Z',
      lifted_by: { pk: 3, username: 'host' },
      active: false,
    };
    const parsed = MemberRestrictionsSchema.parse({
      active: null,
      history: [row],
    });
    expect(parsed.history[0].created_by?.pk).toBe(3);
  });
});
