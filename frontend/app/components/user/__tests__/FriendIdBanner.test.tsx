// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  FriendIdBanner,
  friendIdBanner,
} from '~/components/user/FriendIdBanner';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';

function setUser(
  user: Partial<UserType> | null,
  status: 'resolved' | 'loading' | 'unknown' = 'resolved',
) {
  useUserStore.setState({
    currentUser: (user ?? {}) as UserType,
    currentUserStatus: status,
  });
}

function renderBanner() {
  return render(
    <MemoryRouter>
      <FriendIdBanner />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('friendIdBanner', () => {
  it.each([
    ['signed out', null, null],
    ['signed out with an empty user', {}, null],
    ['missing ID', { pk: 5, steam_account_id: null }, 'missing'],
    ['absent ID', { pk: 5 }, 'missing'],
    [
      'flagged ID',
      { pk: 5, steam_account_id: 123, steam_account_not_found: true },
      'not_found',
    ],
    [
      'verified and flagged',
      {
        pk: 5,
        steam_account_id: 123,
        steam_account_not_found: true,
        steam_account_verified: true,
      },
      null,
    ],
    [
      'unconfirmed ID',
      {
        pk: 5,
        steam_account_id: 123,
        steam_account_not_found: false,
        steam_account_exists_checked: false,
      },
      null,
    ],
    [
      'confirmed ID',
      { pk: 5, steam_account_id: 123, steam_account_exists_checked: true },
      null,
    ],
  ] as const)('%s', (_label, user, expected) => {
    expect(friendIdBanner(user as UserType | null)).toBe(expected);
  });
});

describe('FriendIdBanner', () => {
  it('stays hidden until the current user resolves', () => {
    setUser({ pk: 5, steam_account_id: null }, 'loading');
    renderBanner();
    expect(screen.queryByTestId('friend-id-banner')).toBeNull();
  });

  it('shows nothing to signed-out visitors', () => {
    setUser(null);
    renderBanner();
    expect(screen.queryByTestId('friend-id-banner')).toBeNull();
  });

  it('asks a member without a Friend ID to add one', () => {
    setUser({ pk: 5, steam_account_id: null });
    renderBanner();
    expect(screen.getByTestId('friend-id-banner').textContent).toContain(
      'Add your Steam Friend ID so organizers can invite you to lobbies.',
    );
    const link = screen.getByTestId('friend-id-banner-update');
    expect(link.textContent).toBe('Update Friend ID');
    expect(link.getAttribute('href')).toBe('/user/5?edit=true');
  });

  it('names a Friend ID Steam could not find', () => {
    setUser({ pk: 5, steam_account_id: 123, steam_account_not_found: true });
    renderBanner();
    expect(screen.getByTestId('friend-id-banner').textContent).toContain(
      "Steam couldn't find Friend ID 123. Please check and update it.",
    );
    expect(
      screen.getByTestId('friend-id-banner-update').getAttribute('href'),
    ).toBe('/user/5?edit=true');
  });

  it('hides after dismissal and stays hidden on remount', () => {
    setUser({ pk: 5, steam_account_id: null });
    const { unmount } = renderBanner();
    fireEvent.click(screen.getByTestId('friend-id-banner-dismiss'));
    expect(screen.queryByTestId('friend-id-banner')).toBeNull();
    expect(
      window.sessionStorage.getItem('df:friend-id-banner-dismissed:5:missing'),
    ).toBe('1');
    unmount();
    renderBanner();
    expect(screen.queryByTestId('friend-id-banner')).toBeNull();
  });

  it('dismissing the missing banner does not hide a later not-found one', () => {
    setUser({ pk: 5, steam_account_id: null });
    renderBanner();
    fireEvent.click(screen.getByTestId('friend-id-banner-dismiss'));
    expect(screen.queryByTestId('friend-id-banner')).toBeNull();
    act(() =>
      setUser({ pk: 5, steam_account_id: 123, steam_account_not_found: true }),
    );
    expect(screen.getByTestId('friend-id-banner').textContent).toContain(
      "Steam couldn't find Friend ID 123.",
    );
  });

  it('disappears once the Friend ID is fixed', () => {
    setUser({ pk: 5, steam_account_id: 123, steam_account_not_found: true });
    renderBanner();
    expect(screen.getByTestId('friend-id-banner')).toBeTruthy();
    act(() =>
      useUserStore.getState().patchCurrentUser({
        steam_account_id: 456,
        steam_account_not_found: false,
      }),
    );
    expect(screen.queryByTestId('friend-id-banner')).toBeNull();
  });

  it('still renders and dismisses when sessionStorage throws', () => {
    setUser({ pk: 5, steam_account_id: null });
    const { getItem, setItem } = Storage.prototype;
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(function (
      this: Storage,
      key: string,
    ) {
      if (this === window.sessionStorage) throw new Error('blocked');
      return getItem.call(this, key);
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (
      this: Storage,
      key: string,
      value: string,
    ) {
      if (this === window.sessionStorage) throw new Error('blocked');
      setItem.call(this, key, value);
    });
    renderBanner();
    expect(screen.getByTestId('friend-id-banner')).toBeTruthy();
    fireEvent.click(screen.getByTestId('friend-id-banner-dismiss'));
    expect(screen.queryByTestId('friend-id-banner')).toBeNull();
  });
});
