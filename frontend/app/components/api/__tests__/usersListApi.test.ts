import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ZodError } from 'zod';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));

vi.mock('~/components/api/axios', () => ({ default: { get, post } }));

import { fetchMaintainers, fetchUsers } from '../userAPI';

describe('users list API', () => {
  beforeEach(() => {
    get.mockReset();
    post.mockReset();
    post.mockResolvedValue({ data: {} });
  });

  it('fetchUsers issues no avatar refresh POST', async () => {
    get.mockResolvedValue({ data: [] });
    await fetchUsers();
    expect(post).not.toHaveBeenCalled();
    expect(get).toHaveBeenCalledWith('/users/');
  });

  const row = {
    pk: 1,
    username: null,
    nickname: '',
    discordNickname: 'Player One',
    avatar: 'a1b2c3hash',
    avatarUrl: 'https://cdn.example.test/avatars/1000/a1b2c3hash.png',
    discordId: '1000',
    steam_account_id: 42,
    positions: {
      pk: 3,
      carry: 1,
      mid: 0,
      offlane: 2,
      soft_support: 0,
      hard_support: 5,
    },
  };

  it('fetchUsers parses a public list body', async () => {
    get.mockResolvedValue({ data: [row, { ...row, pk: 2, positions: null }] });
    expect(await fetchUsers()).toEqual([
      row,
      { ...row, pk: 2, positions: null },
    ]);
  });

  it('fetchUsers strips fields outside the public contract', async () => {
    get.mockResolvedValue({ data: [{ ...row, is_staff: true, email: 'x' }] });
    expect(await fetchUsers()).toEqual([row]);
  });

  it('fetchUsers rejects a malformed body', async () => {
    get.mockResolvedValue({ data: [{ ...row, pk: 'one' }] });
    await expect(fetchUsers()).rejects.toBeInstanceOf(ZodError);
  });

  it('fetchMaintainers rejects a malformed body', async () => {
    get.mockResolvedValue({ data: { results: [] } });
    await expect(fetchMaintainers()).rejects.toBeInstanceOf(ZodError);
  });

  it('fetchMaintainers hits the maintainers endpoint', async () => {
    get.mockResolvedValue({ data: [] });
    await fetchMaintainers();
    expect(get).toHaveBeenCalledWith('/users/maintainers/');
  });
});
