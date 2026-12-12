import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';
import {
  getMembershipSync,
  patchMembershipSync,
  reconcileMembershipSync,
} from '../api';
import { status } from './fixtures';

const { get, patch, post } = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
  post: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: { get, patch, post } }));
beforeEach(() => vi.resetAllMocks());

describe('membership sync API', () => {
  it('parses status', async () => {
    get.mockResolvedValue({ data: status });
    expect(await getMembershipSync(7)).toEqual(status);
    expect(get).toHaveBeenCalledWith(
      '/organizations/7/discord-membership-sync/',
    );
  });
  it('rejects malformed status with ZodError', async () => {
    get.mockResolvedValue({ data: { ...status, generation: '3' } });
    await expect(getMembershipSync(7)).rejects.toBeInstanceOf(ZodError);
  });
  it('sends expected_generation for config and queued reconciliation', async () => {
    patch.mockResolvedValue({ data: status });
    post.mockResolvedValue({
      status: 202,
      data: { ...status, state: 'pending' },
    });
    await patchMembershipSync(7, { enabled: true, expected_generation: 3 });
    expect(patch).toHaveBeenCalledWith(
      '/organizations/7/discord-membership-sync/',
      { enabled: true, expected_generation: 3 },
    );
    expect(
      (await reconcileMembershipSync(7, { expected_generation: 3 })).state,
    ).toBe('pending');
    expect(post).toHaveBeenCalledWith(
      '/organizations/7/discord-membership-sync/reconcile/',
      { expected_generation: 3 },
    );
  });
});
