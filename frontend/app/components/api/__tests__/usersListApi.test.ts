import { beforeEach, describe, expect, it, vi } from 'vitest';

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

  it('fetchUsers returns raw rows unchanged', async () => {
    const row = {
      pk: 1,
      username: null,
      nickname: '',
      avatar: 'a1b2c3hash',
      discordId: '1000',
    };
    get.mockResolvedValue({ data: [row] });
    expect(await fetchUsers()).toEqual([row]);
  });

  it('fetchMaintainers hits the maintainers endpoint', async () => {
    get.mockResolvedValue({ data: [] });
    await fetchMaintainers();
    expect(get).toHaveBeenCalledWith('/users/maintainers/');
  });
});
