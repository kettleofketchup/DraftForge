import { describe, expect, it } from 'vitest';
import {
  CANDIDATE_SOURCES,
  CandidatesResponseSchema,
  DEFAULT_CANDIDATE_FILTERS,
} from '../schemas';
import { candidateRow, candidatesResponse } from './fixtures';

describe('candidate audience protocol', () => {
  it('starts with all org members and signed-up and messaged players hidden', () => {
    expect(CANDIDATE_SOURCES).toEqual(['all', 'recent', 'active', 'discord']);
    expect(DEFAULT_CANDIDATE_FILTERS).toEqual({
      source: 'all',
      n: 3,
      days: 30,
      q: '',
      minMmr: null,
      maxMmr: null,
      hideSignedUp: true,
      hideMessaged: true,
    });
  });

  it('parses an All response without changing the envelope or rows', () => {
    const response = candidatesResponse(
      [candidateRow({ recent_count: null })],
      {
        source: 'all',
      },
    );
    expect(CandidatesResponseSchema.parse(response)).toEqual(response);
  });
});
