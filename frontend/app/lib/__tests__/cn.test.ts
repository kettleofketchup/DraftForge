import { describe, expect, it } from 'vitest';

import { cn } from '~/lib/utils';

describe('cn', () => {
  it('lets the last theme radius, font or shadow win', () => {
    expect(cn('rounded-button', 'rounded-full')).toBe('rounded-full');
    expect(cn('rounded-xl', 'rounded-card')).toBe('rounded-card');
    expect(cn('rounded-lg', 'rounded-section')).toBe('rounded-section');
    expect(cn('font-sans', 'font-heading')).toBe('font-heading');
    expect(cn('shadow-sm', 'shadow-elevated')).toBe('shadow-elevated');
  });

  it('keeps a card edge next to a shadow', () => {
    expect(cn('shadow-sm', 'card-edge')).toBe('shadow-sm card-edge');
  });

  it('keeps font-heading next to a weight', () => {
    expect(cn('font-semibold', 'font-heading')).toBe(
      'font-semibold font-heading',
    );
  });
});
