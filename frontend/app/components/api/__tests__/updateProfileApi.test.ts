import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const post = vi.hoisted(() => vi.fn());
vi.mock('../axios', () => ({ default: { post } }));

import { UpdateProfile } from '../userAPI';

// backend/user/serializers.py UserSerializer, as profile_update returns it.
const body = {
  pk: 7,
  username: 'player',
  nickname: '',
  discordNickname: null,
  is_staff: false,
  is_active: true,
  is_superuser: false,
  avatar: 'a_1b2c3d4e5f',
  discordId: '123456789012345678',
  steam_account_id: 456,
  steam_account_verified: false,
  steam_account_verified_at: null,
  steam_account_exists_checked: true,
  steam_account_not_found: false,
  avatarUrl: 'https://cdn.discordapp.com/avatars/123/a_1b2c3d4e5f.png',
  email: '',
  date_joined: '2026-12-11T00:00:00Z',
  positions: {
    pk: 1,
    carry: 0,
    mid: 0,
    offlane: 0,
    soft_support: 0,
    hard_support: 0,
  },
  default_organization: null,
  admin_organization_ids: [],
  staff_organization_ids: [],
  admin_league_ids: [],
  staff_league_ids: [],
};

beforeEach(() => {
  post.mockReset();
});

describe('UpdateProfile', () => {
  it('parses the serialized user', async () => {
    post.mockResolvedValue({ data: body });
    await expect(
      UpdateProfile({ steam_account_id: 456 }),
    ).resolves.toMatchObject({
      pk: 7,
      avatar: 'a_1b2c3d4e5f',
      steam_account_id: 456,
      steam_account_exists_checked: true,
    });
  });

  it.each([
    ['a non-numeric Friend ID', { ...body, steam_account_id: 'x' }],
    ['a missing username', { ...body, username: undefined }],
    ['a non-boolean Steam flag', { ...body, steam_account_not_found: 'no' }],
  ])('rejects %s', async (_label, data) => {
    post.mockResolvedValue({ data });
    await expect(UpdateProfile({})).rejects.toBeInstanceOf(ZodError);
  });
});
