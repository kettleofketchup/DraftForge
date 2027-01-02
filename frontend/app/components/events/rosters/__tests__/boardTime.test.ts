import { describe, expect, it } from 'vitest';

import { compactAgo } from '../boardTime';

const now = new Date('2027-01-10T12:00:00Z');

describe('compactAgo', () => {
  it.each([
    ['2027-01-10T11:59:30Z', 'now'],
    ['2027-01-10T11:55:00Z', '5m'],
    ['2027-01-10T09:00:00Z', '3h'],
    ['2027-01-08T12:00:00Z', '2d'],
    ['2026-12-27T12:00:00Z', '2w'],
    ['2026-10-10T12:00:00Z', '3mo'],
    ['2025-01-01T12:00:00Z', '2y'],
    ['2027-01-11T12:00:00Z', 'now'],
  ])('%s -> %s', (iso, expected) => {
    expect(compactAgo(iso, now)).toBe(expected);
  });

  it('returns unparseable input unchanged', () => {
    expect(compactAgo('nope', now)).toBe('nope');
  });
});
