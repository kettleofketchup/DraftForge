import { beforeEach, describe, expect, it, vi } from 'vitest';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('~/components/api/axios', () => ({ default: { get } }));

import { searchUsers } from '../userAPI';

describe('searchUsers', () => {
  beforeEach(() => {
    get.mockReset();
    get.mockResolvedValue({ data: [] });
  });

  it('sends only q for a site-wide search', async () => {
    await searchUsers('sam');
    expect(get).toHaveBeenCalledWith('/users/search/', {
      params: { q: 'sam' },
    });
  });

  it('sends org_id with the org_members scope', async () => {
    await searchUsers('sam', 7, undefined, 'org_members');
    expect(get).toHaveBeenCalledWith('/users/search/', {
      params: { q: 'sam', org_id: 7, scope: 'org_members' },
    });
  });
});
