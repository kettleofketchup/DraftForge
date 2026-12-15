// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({ updateProfileFriendId: vi.fn() }));

import type { UserType } from '~/index';
import { useUserStore } from '~/store/userStore';
import { updateProfileFriendId } from '../api';
import { useUpdateProfileFriendId } from '../queries';

const updated = {
  pk: 7,
  steam_account_id: 5555,
  steam_account_verified: false,
  steam_account_verified_at: null,
  steam_account_exists_checked: false,
  steam_account_not_found: false,
};

describe('useUpdateProfileFriendId', () => {
  beforeEach(() => {
    useUserStore.setState({
      currentUser: {
        pk: 7,
        username: 'player',
        steam_account_id: 4242,
        steam_account_verified: true,
        steam_account_verified_at: '2026-11-22T10:00:00+00:00',
        steam_account_not_found: true,
      } as UserType,
    });
  });

  it('patches the current user and invalidates the profile queries', async () => {
    vi.mocked(updateProfileFriendId).mockResolvedValueOnce(updated);
    const qc = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const invalidate = vi.spyOn(qc, 'invalidateQueries');
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useUpdateProfileFriendId(), {
      wrapper,
    });

    await act(() => result.current.mutateAsync(5555));

    expect(updateProfileFriendId).toHaveBeenCalledWith(5555);
    const user = useUserStore.getState().currentUser;
    expect(user.steam_account_id).toBe(5555);
    expect(user.steam_account_verified).toBe(false);
    expect(user.steam_account_not_found).toBe(false);
    expect(user.username).toBe('player');
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['userProfile', 7] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['user', 7] });
  });
});
