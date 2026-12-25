// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserCacheStore } from '~/store/userCacheStore';
import { useUserStore } from '~/store/userStore';
import { UsersPage } from '../users';

const { fetchUsers } = vi.hoisted(() => ({ fetchUsers: vi.fn() }));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  fetchUsers,
}));

vi.mock('~/components/user/VirtualizedUserGrid', () => ({
  VirtualizedUserGrid: ({ users }: { users: { pk: number }[] }) => (
    <ul data-testid="user-grid">
      {users.map((u) => (
        <li key={u.pk} data-testid={`user-${u.pk}`} />
      ))}
    </ul>
  ),
}));

describe('UsersPage', () => {
  beforeEach(() => {
    fetchUsers.mockReset();
    useUserStore.setState({
      currentUser: { pk: 1, username: 'me' },
      globalUserPks: [],
      usersError: null,
      hasHydrated: true,
    });
    useUserCacheStore.getState().reset();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('shows a loading skeleton while the first request is pending', () => {
    fetchUsers.mockReturnValue(new Promise(() => {}));
    render(<UsersPage />);
    expect(screen.getByRole('status', { name: 'Loading users' })).toBeTruthy();
  });

  it('shows the empty state when the request returns no users', async () => {
    fetchUsers.mockResolvedValue([]);
    render(<UsersPage />);
    expect(await screen.findByText('No Users Found')).toBeTruthy();
    expect(screen.queryByTestId('users-error')).toBeNull();
  });

  it('shows an error with retry instead of the empty state when the request fails', async () => {
    fetchUsers.mockRejectedValueOnce(new Error('Network Error'));
    render(<UsersPage />);

    const alert = await screen.findByTestId('users-error');
    expect(alert.textContent).toContain('Could not load users.');
    expect(screen.queryByText('No Users Found')).toBeNull();

    fetchUsers.mockResolvedValueOnce([{ pk: 7, username: 'retry_user' }]);
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

    expect(await screen.findByTestId('user-7')).toBeTruthy();
    await waitFor(() => expect(screen.queryByTestId('users-error')).toBeNull());
    expect(fetchUsers).toHaveBeenCalledTimes(2);
  });

  it('keeps cached users visible and flags a failed background refresh', async () => {
    useUserCacheStore.getState().upsert([{ pk: 3, username: 'cached_user' }]);
    useUserStore.setState({ globalUserPks: [3] });
    fetchUsers.mockRejectedValueOnce(new Error('Network Error'));
    render(<UsersPage />);

    expect(await screen.findByTestId('users-error')).toBeTruthy();
    expect(screen.getByTestId('user-3')).toBeTruthy();
  });
});
