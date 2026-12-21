import { describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { post } }));

import { updateProfileFriendId } from '../api';

const body = {
  pk: 7,
  username: 'player',
  nickname: null,
  steam_account_id: 4242,
  steam_account_verified: false,
  steam_account_verified_at: null,
  steam_account_exists_checked: false,
  steam_account_not_found: false,
  admin_organization_ids: [],
};

describe('updateProfileFriendId', () => {
  it('posts the Friend ID and parses the user', async () => {
    post.mockResolvedValueOnce({ data: body });
    await expect(updateProfileFriendId(4242)).resolves.toEqual({
      pk: 7,
      steam_account_id: 4242,
      steam_account_verified: false,
      steam_account_verified_at: null,
      steam_account_exists_checked: false,
      steam_account_not_found: false,
    });
    expect(post).toHaveBeenCalledWith('/profile_update', {
      steam_account_id: 4242,
    });
  });

  it('rejects a malformed body', async () => {
    post.mockResolvedValueOnce({ data: { pk: 7 } });
    await expect(updateProfileFriendId(4242)).rejects.toBeInstanceOf(ZodError);
  });
});
