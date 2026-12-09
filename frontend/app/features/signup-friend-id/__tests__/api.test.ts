import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { post, patch } = vi.hoisted(() => ({ post: vi.fn(), patch: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { post, patch } }));

import { setMyFriendId, setSignupFriendId } from '../api';

const row = {
  id: 1,
  event: 2,
  user: 3,
  username: 'player',
  user_avatar: null,
  user_data: null,
  dota_profile: null,
  suggested_mmr: null,
  suggested_mmr_range: null,
  suggested_mmr_range_source: 'none',
  event_team: null,
  signup_type: 'user',
  status: 'pending_approval',
  unmet_requirements: [],
  waitlist_position: null,
  created_at: '2026-11-01T10:00:00Z',
  updated_at: '2026-11-01T10:00:00Z',
};

const profile = {
  id: 4,
  steam_account_id: 424242,
  steam_account_verified: false,
  steam_account_verified_at: null,
  steam_account_exists_checked: false,
};

describe('signup Friend ID api', () => {
  beforeEach(() => {
    post.mockReset();
    patch.mockReset();
  });

  it('posts the staff fill and parses the signup', async () => {
    post.mockResolvedValue({ data: row });
    const parsed = await setSignupFriendId(1, '424242');
    expect(post).toHaveBeenCalledWith('/events/signups/1/friend-id/', {
      steam_account_id: '424242',
    });
    expect(parsed.unmet_requirements).toEqual([]);
  });

  it('rejects a malformed signup body', async () => {
    post.mockResolvedValue({ data: { id: 'x' } });
    await expect(setSignupFriendId(1, '1')).rejects.toBeInstanceOf(ZodError);
  });

  it('patches the member org profile and parses the Friend ID fields', async () => {
    patch.mockResolvedValue({ data: profile });
    const parsed = await setMyFriendId(9, '424242');
    expect(patch).toHaveBeenCalledWith(
      '/organizations/9/my-dota-profile/update/',
      { steam_account_id: '424242' },
    );
    expect(parsed.steam_account_id).toBe(424242);
  });

  it('rejects a malformed profile body', async () => {
    patch.mockResolvedValue({ data: { steam_account_id: 'x' } });
    await expect(setMyFriendId(9, '1')).rejects.toBeInstanceOf(ZodError);
  });
});
