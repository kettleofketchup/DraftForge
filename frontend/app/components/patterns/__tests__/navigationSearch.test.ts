import { describe, expect, it } from 'vitest';
import { matchesSearch, searchTerms } from '../navigationSearch';

describe('navigation search', () => {
  it('tokenizes case and whitespace', () => {
    expect(searchTerms('  MeMbers  POINTS ')).toEqual(['members', 'points']);
  });
  it('requires every substring', () => {
    expect(matchesSearch('Members contribution points', ['mem', 'point'])).toBe(
      true,
    );
    expect(matchesSearch('Members', ['members', 'points'])).toBe(false);
  });
  it('matches empty queries', () => {
    expect(matchesSearch('Anything', searchTerms('   '))).toBe(true);
  });
});
