import { afterEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import { getCandidates } from '../api';
import { DEFAULT_CANDIDATE_FILTERS } from '../schemas';
import { candidateRow, candidatesResponse } from './fixtures';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get } }));

afterEach(() => get.mockReset());

const URL = '/organizations/1/promotion/events/9/candidates/';

describe('getCandidates', () => {
  it('requests all org members with no narrowing by default', async () => {
    const body = candidatesResponse([candidateRow()], { source: 'all' });
    get.mockResolvedValue({ data: body });

    await expect(
      getCandidates(1, 9, DEFAULT_CANDIDATE_FILTERS),
    ).resolves.toEqual(body);
    expect(get).toHaveBeenCalledWith(URL, {
      params: {
        source: 'all',
        n: 3,
        days: 30,
        hide_signed_up: false,
        hide_messaged: false,
      },
    });
  });

  it('sends explicit narrowing when chosen', async () => {
    get.mockResolvedValue({
      data: candidatesResponse([], {
        source: 'active',
        days: 7,
        min_mmr: 2000,
        max_mmr: 4000,
      }),
    });

    await getCandidates(1, 9, {
      source: 'active',
      n: 3,
      days: 7,
      q: 'ana',
      minMmr: 2000,
      maxMmr: 4000,
      hideSignedUp: true,
      hideMessaged: true,
    });
    expect(get).toHaveBeenCalledWith(URL, {
      params: {
        source: 'active',
        n: 3,
        days: 7,
        hide_signed_up: true,
        hide_messaged: true,
        q: 'ana',
        min_mmr: 2000,
        max_mmr: 4000,
      },
    });
  });

  it('rejects an unknown source', async () => {
    get.mockResolvedValue({
      data: { ...candidatesResponse([]), source: 'everyone' },
    });
    await expect(
      getCandidates(1, 9, DEFAULT_CANDIDATE_FILTERS),
    ).rejects.toBeInstanceOf(ZodError);
  });
});
