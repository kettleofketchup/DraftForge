// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { toastSuccess, toastError } = vi.hoisted(() => ({
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: { success: toastSuccess, error: toastError },
}));
vi.mock('~/features/profile-friend-id/api', () => ({
  updateProfileFriendId: vi.fn(),
}));
vi.mock('~/components/api/userProfileApi', () => ({
  patchBaseProfile: vi.fn(),
}));
vi.mock('~/components/user/UserAvatar', () => ({ UserAvatar: () => null }));

import { updateProfileFriendId } from '~/features/profile-friend-id/api';
import type { UserType } from '~/index';
import type { UserProfileEntry } from '~/store/userProfileTypes';
import { useUserStore } from '~/store/userStore';
import BaseTab from '../EditProfileModal/tabs/BaseTab';

const profile: UserProfileEntry = {
  pk: 7,
  base: { nickname: 'Player', avatar: null },
  gameUser: {},
  orgProfiles: {},
  _fetchedAt: 0,
};

function setUser(friendId: number | null, verified = false): void {
  useUserStore.setState({
    currentUser: {
      pk: 7,
      username: 'player',
      steam_account_id: friendId,
      steam_account_verified: verified,
    } as UserType,
  });
}

function renderTab(onClose = vi.fn()) {
  const qc = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  });
  render(
    <QueryClientProvider client={qc}>
      <BaseTab profile={profile} onClose={onClose} />
    </QueryClientProvider>,
  );
  return { onClose };
}

function httpError(status: number, data: unknown): AxiosError {
  const response = {
    status,
    data,
    statusText: '',
    headers: {},
    config: { headers: new AxiosHeaders() },
  } as AxiosResponse;
  return new AxiosError(
    'failed',
    String(status),
    undefined,
    undefined,
    response,
  );
}

function saved(friendId: number) {
  return {
    pk: 7,
    steam_account_id: friendId,
    steam_account_verified: false,
    steam_account_verified_at: null,
    steam_account_exists_checked: false,
  };
}

describe('BaseTab Friend ID', () => {
  beforeEach(() => {
    vi.mocked(updateProfileFriendId).mockReset();
    toastSuccess.mockReset();
    toastError.mockReset();
  });

  it('shows a focused input when no Friend ID is set and saves it', async () => {
    setUser(null);
    vi.mocked(updateProfileFriendId).mockResolvedValueOnce(saved(4242));
    const { onClose } = renderTab();

    const input = screen.getByTestId('edit-user-friend-id');
    await waitFor(() => expect(document.activeElement).toBe(input));
    expect(screen.queryByTestId('edit-user-friend-id-current')).toBeNull();

    fireEvent.change(input, { target: { value: '4242' } });
    fireEvent.click(screen.getByTestId('edit-user-save'));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(updateProfileFriendId).toHaveBeenCalledWith(4242);
    expect(useUserStore.getState().currentUser.steam_account_id).toBe(4242);
    expect(toastSuccess).toHaveBeenCalledWith('Profile updated');
  });

  it('shows a set Friend ID read-only until Change is clicked', () => {
    setUser(1234);
    renderTab();

    expect(screen.getByTestId('edit-user-friend-id-value')).toHaveTextContent(
      '1234',
    );
    expect(screen.queryByTestId('edit-user-friend-id')).toBeNull();
    expect(screen.queryByText(/contact an admin/i)).toBeNull();

    fireEvent.click(screen.getByTestId('edit-user-friend-id-change'));
    expect(screen.getByTestId('edit-user-friend-id')).toBeInTheDocument();
    expect(
      screen.queryByTestId('edit-user-friend-id-verified-warning'),
    ).toBeNull();

    fireEvent.click(screen.getByTestId('edit-user-friend-id-keep'));
    expect(screen.queryByTestId('edit-user-friend-id')).toBeNull();
  });

  it('warns that changing a verified Friend ID removes verification', async () => {
    setUser(1234, true);
    vi.mocked(updateProfileFriendId).mockResolvedValueOnce(saved(5678));
    const { onClose } = renderTab();

    expect(screen.getByTestId('edit-user-friend-id-verified')).toBeVisible();
    fireEvent.click(screen.getByTestId('edit-user-friend-id-change'));
    expect(
      screen.getByTestId('edit-user-friend-id-verified-warning'),
    ).toHaveTextContent(/removes the verification/);

    fireEvent.change(screen.getByTestId('edit-user-friend-id'), {
      target: { value: '5678' },
    });
    fireEvent.click(screen.getByTestId('edit-user-save'));

    await waitFor(() => expect(onClose).toHaveBeenCalled());
    const user = useUserStore.getState().currentUser;
    expect(user.steam_account_id).toBe(5678);
    expect(user.steam_account_verified).toBe(false);
  });

  it('does not call the API when the input is unchanged', async () => {
    setUser(1234);
    const { onClose } = renderTab();
    fireEvent.click(screen.getByTestId('edit-user-save'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(updateProfileFriendId).not.toHaveBeenCalled();
  });

  it('rejects non-digit input before calling the API', async () => {
    setUser(null);
    const { onClose } = renderTab();
    fireEvent.change(screen.getByTestId('edit-user-friend-id'), {
      target: { value: 'abc' },
    });
    fireEvent.submit(screen.getByTestId('edit-user-save').closest('form')!);
    expect(
      await screen.findByText('Friend ID must be digits only'),
    ).toBeInTheDocument();
    expect(updateProfileFriendId).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
  });

  it.each([
    [
      400,
      {
        error: 'No Steam account has Friend ID 999. Check the number.',
        code: 'steam_account_not_found',
      },
      'No Steam account has Friend ID 999. Check the number.',
    ],
    [
      409,
      { error: 'This Friend ID is already linked to another account' },
      'This Friend ID is already linked to another account',
    ],
    [
      429,
      {
        error: 'Too many Friend ID checks. Try again in an hour.',
        code: 'steam_lookup_rate_limited',
      },
      'Too many Friend ID checks. Try again in an hour.',
    ],
  ])(
    'maps a %i error onto the field and keeps the modal open',
    async (status, body, message) => {
      setUser(null);
      vi.mocked(updateProfileFriendId).mockRejectedValueOnce(
        httpError(status, body),
      );
      const { onClose } = renderTab();
      fireEvent.change(screen.getByTestId('edit-user-friend-id'), {
        target: { value: '999' },
      });
      fireEvent.click(screen.getByTestId('edit-user-save'));

      expect(await screen.findByText(message)).toBeInTheDocument();
      expect(onClose).not.toHaveBeenCalled();
      expect(toastError).not.toHaveBeenCalled();
    },
  );

  it('toasts an unexpected error', async () => {
    setUser(null);
    vi.mocked(updateProfileFriendId).mockRejectedValueOnce(
      httpError(500, { detail: 'boom' }),
    );
    const { onClose } = renderTab();
    fireEvent.change(screen.getByTestId('edit-user-friend-id'), {
      target: { value: '999' },
    });
    fireEvent.click(screen.getByTestId('edit-user-save'));
    await waitFor(() => expect(toastError).toHaveBeenCalledWith('boom'));
    expect(onClose).not.toHaveBeenCalled();
  });
});
