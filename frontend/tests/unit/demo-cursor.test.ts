import { describe, expect, it } from 'vitest';
import { utcLocalInput } from '../playwright/fixtures/demo-cursor';

describe('utcLocalInput', () => {
  it('formats a UTC instant for a datetime-local input', () => {
    expect(utcLocalInput(new Date(Date.UTC(2026, 11, 8, 18, 0)))).toBe(
      '2026-12-08T18:00',
    );
  });

  it('ignores the host DST gap', () => {
    expect(utcLocalInput(new Date(Date.UTC(2026, 2, 29, 1, 30)))).toBe(
      '2026-03-29T01:30',
    );
  });
});
