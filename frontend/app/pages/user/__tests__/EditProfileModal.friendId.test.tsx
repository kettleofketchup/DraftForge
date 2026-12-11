// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { AxiosError, AxiosHeaders, type AxiosResponse } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { EditProfileModal } from '~/pages/user/EditProfileModal';
import BaseTab from '~/pages/user/EditProfileModal/tabs/BaseTab';
import type { UserProfileEntry } from '~/store/userProfileTypes';
import { useUserStore } from '~/store/userStore';

const api = vi.hoisted(() => ({
  UpdateProfile: vi.fn(),
  patchBaseProfile: vi.fn(),
}));
vi.mock('~/components/api/userAPI', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  UpdateProfile: api.UpdateProfile,
  fetchCurrentUser: () => new Promise(() => {}),
}));
vi.mock('~/components/api/userProfileApi', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  patchBaseProfile: api.patchBaseProfile,
  getUserProfile: () => Promise.resolve(profile),
}));
vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn(), warning: vi.fn() },
}));

const profile = vi.hoisted(() => ({
  pk: 5,
  base: { nickname: 'Me', avatar: null },
  gameUser: {},
  orgProfiles: {},
  _fetchedAt: 0,
})) as unknown as UserProfileEntry;

function setUser(user: Partial<UserType>) {
  useUserStore.setState({
    currentUser: { pk: 5, username: 'me', ...user } as UserType,
    currentUserStatus: 'resolved',
  });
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

function renderTab(onClose = vi.fn()) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BaseTab profile={profile} onClose={onClose} />
    </QueryClientProvider>,
  );
  return { onClose };
}

function friendIdInput(): HTMLInputElement {
  return screen.getByTestId('edit-profile-friend-id') as HTMLInputElement;
}

function save() {
  fireEvent.click(screen.getByTestId('edit-user-save'));
}

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => cleanup());

describe('BaseTab Friend ID editor', () => {
  it('saves a new Friend ID and patches the current user', async () => {
    setUser({ steam_account_id: null });
    api.UpdateProfile.mockResolvedValue({
      pk: 5,
      username: 'me',
      nickname: 'Me',
      steam_account_id: 456,
      steam_account_not_found: false,
      steam_account_exists_checked: true,
    });
    const { onClose } = renderTab();
    fireEvent.change(friendIdInput(), { target: { value: ' 456 ' } });
    save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.UpdateProfile).toHaveBeenCalledWith({ steam_account_id: 456 });
    expect(api.patchBaseProfile).not.toHaveBeenCalled();
    const current = useUserStore.getState().currentUser;
    expect(current.steam_account_id).toBe(456);
    expect(current.steam_account_not_found).toBe(false);
  });

  it('sends the nickname with a changed Friend ID in one request', async () => {
    setUser({ steam_account_id: 123 });
    api.UpdateProfile.mockResolvedValue({
      pk: 5,
      username: 'me',
      nickname: 'New',
      steam_account_id: 456,
    });
    const { onClose } = renderTab();
    fireEvent.change(screen.getByTestId('edit-user-nickname'), {
      target: { value: 'New' },
    });
    fireEvent.change(friendIdInput(), { target: { value: '456' } });
    save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.UpdateProfile).toHaveBeenCalledWith({
      steam_account_id: 456,
      nickname: 'New',
    });
    expect(api.patchBaseProfile).not.toHaveBeenCalled();
  });

  it('a nickname-only save never sends the Friend ID', async () => {
    setUser({ steam_account_id: 123, steam_account_not_found: true });
    api.patchBaseProfile.mockResolvedValue({ nickname: 'New' });
    const { onClose } = renderTab();
    fireEvent.change(screen.getByTestId('edit-user-nickname'), {
      target: { value: 'New' },
    });
    save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.patchBaseProfile).toHaveBeenCalledWith({ nickname: 'New' });
    expect(api.UpdateProfile).not.toHaveBeenCalled();
    expect(useUserStore.getState().currentUser.nickname).toBe('New');
  });

  it('prefills the stored ID and closes without a request when nothing changed', async () => {
    setUser({ steam_account_id: 123 });
    const { onClose } = renderTab();
    expect(friendIdInput().value).toBe('123');
    expect(screen.queryByTestId('edit-profile-friend-id-recheck')).toBeNull();
    save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.UpdateProfile).not.toHaveBeenCalled();
    expect(api.patchBaseProfile).not.toHaveBeenCalled();
  });

  it('shows the not-found hint and re-checks the same flagged ID', async () => {
    setUser({ steam_account_id: 123, steam_account_not_found: true });
    api.UpdateProfile.mockResolvedValue({
      pk: 5,
      username: 'me',
      steam_account_id: 123,
      steam_account_not_found: false,
    });
    const { onClose } = renderTab();
    expect(
      screen.getByTestId('edit-profile-friend-id-not-found-hint').textContent,
    ).toBe(
      "Steam couldn't find 123. Check the number on your Dota 2 profile or Steam friends page.",
    );
    fireEvent.click(screen.getByTestId('edit-profile-friend-id-recheck'));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.UpdateProfile).toHaveBeenCalledWith({ steam_account_id: 123 });
    expect(useUserStore.getState().currentUser.steam_account_not_found).toBe(
      false,
    );
  });

  it('rejects letters before sending anything', async () => {
    setUser({ steam_account_id: null });
    renderTab();
    fireEvent.change(friendIdInput(), { target: { value: '12a' } });
    save();
    expect(
      await screen.findByText('Friend ID must be digits only'),
    ).toBeTruthy();
    expect(api.UpdateProfile).not.toHaveBeenCalled();
  });

  it.each([
    [
      400,
      {
        error:
          'Steam has no account with Friend ID 456. Check the number on your Dota 2 profile or Steam friends page and enter it again. Entering the same number checks it again.',
        code: 'steam_account_not_found',
      },
    ],
    [
      403,
      {
        error:
          'Your Friend ID was verified by site staff; contact them to change it.',
        code: 'steam_account_verified_elsewhere',
      },
    ],
    [409, { error: 'This Friend ID is already linked to another account' }],
    [
      429,
      {
        error: 'Too many Friend ID checks. Try again in an hour.',
        code: 'steam_lookup_rate_limited',
      },
    ],
    [
      503,
      {
        error:
          "Steam couldn't be reached to re-check Friend ID 456. Try again in a few minutes or enter a different number.",
        code: 'steam_unreachable_recheck',
      },
    ],
  ])('shows a %i refusal inline', async (status, body) => {
    setUser({ steam_account_id: null });
    api.UpdateProfile.mockRejectedValue(httpError(status, body));
    const { onClose } = renderTab();
    fireEvent.change(friendIdInput(), { target: { value: '456' } });
    save();
    expect(await screen.findByText(body.error)).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('shows a verified ID read-only with the verifier copy', () => {
    setUser({
      steam_account_id: 123,
      steam_account_verified: true,
      steam_account_not_found: true,
    });
    renderTab();
    expect(screen.queryByTestId('edit-profile-friend-id')).toBeNull();
    expect(
      screen.getByTestId('edit-profile-friend-id-readonly').textContent,
    ).toContain('Verified by site staff, contact them to change it');
    expect(screen.queryByTestId('edit-profile-friend-id-recheck')).toBeNull();
  });
});

describe('BaseTab for staff editing another member', () => {
  it('shows no Friend ID field and never sends one', async () => {
    useUserStore.setState({
      currentUser: {
        pk: 9,
        username: 'staff',
        is_staff: true,
        steam_account_id: 777,
      } as UserType,
      currentUserStatus: 'resolved',
    });
    api.patchBaseProfile.mockResolvedValue({ nickname: 'Renamed' });
    const { onClose } = renderTab();
    expect(screen.queryByTestId('edit-profile-friend-id')).toBeNull();
    expect(screen.queryByTestId('edit-profile-friend-id-readonly')).toBeNull();
    fireEvent.change(screen.getByTestId('edit-user-nickname'), {
      target: { value: 'Renamed' },
    });
    save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(api.UpdateProfile).not.toHaveBeenCalled();
    expect(api.patchBaseProfile).toHaveBeenCalledWith({ nickname: 'Renamed' });
  });
});

describe('EditProfileModal', () => {
  it('opens on the Base tab with the Friend ID field', async () => {
    setUser({ steam_account_id: null });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <EditProfileModal userPk={5} open onOpenChange={vi.fn()} />
      </QueryClientProvider>,
    );
    expect(await screen.findByTestId('edit-profile-friend-id')).toBeTruthy();
    expect(
      screen.getByTestId('edit-user-tab-base').getAttribute('data-state'),
    ).toBe('active');
  });
});
