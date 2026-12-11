// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import type { ReactNode } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { SignupBody } from '~/components/api/eventsAPI';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';

const h = vi.hoisted(() => ({
  signupForEvent: vi.fn(),
  warning: vi.fn(),
}));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  signupForEvent: h.signupForEvent,
}));
vi.mock('sonner', () => ({
  toast: { warning: h.warning, success: vi.fn(), error: vi.fn() },
}));

import { markStoredFriendIdNotFound, useSignupMutation } from '../useEvent';

const NOTICE =
  "Steam couldn't be reached to confirm your Friend ID 123. You're signed up; organizers will see it as unconfirmed.";

const notFound = {
  response: {
    status: 400,
    data: {
      error: 'Steam has no account with Friend ID 123.',
      reasons: [],
      code: 'steam_account_not_found',
      field: 'steam_account_id',
    },
  },
};

function setUser(extra: Partial<UserType> = {}): void {
  useUserStore.setState({
    currentUser: {
      pk: 7,
      username: 'player',
      steam_account_id: 123,
      ...extra,
    } as UserType,
  });
}

function renderMutation() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return renderHook(() => useSignupMutation(5), { wrapper }).result;
}

describe('useSignupMutation Friend ID results', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    setUser();
  });

  it('shows the unconfirmed notice as a warning and applies user_steam', async () => {
    h.signupForEvent.mockResolvedValue({
      id: 1,
      status: 'confirmed',
      friend_id_notice: NOTICE,
      user_steam: {
        steam_account_id: 123,
        steam_account_exists_checked: false,
        steam_account_not_found: false,
      },
    });
    const result = renderMutation();
    await act(() => result.current.mutateAsync({ intent: 'rsvp' }));
    expect(h.warning).toHaveBeenCalledWith(NOTICE);
    expect(useUserStore.getState().currentUser.steam_account_not_found).toBe(
      false,
    );
  });

  it('shows no warning without a notice', async () => {
    h.signupForEvent.mockResolvedValue({
      id: 1,
      status: 'confirmed',
      friend_id_notice: null,
      user_steam: null,
    });
    const result = renderMutation();
    await act(() => result.current.mutateAsync({ intent: 'rsvp' }));
    expect(h.warning).not.toHaveBeenCalled();
  });

  it('flags the stored Friend ID when Steam could not find it', async () => {
    h.signupForEvent.mockRejectedValue(notFound);
    const result = renderMutation();
    await act(async () => {
      await expect(
        result.current.mutateAsync({ intent: 'rsvp', profile: {} }),
      ).rejects.toBe(notFound);
    });
    expect(useUserStore.getState().currentUser.steam_account_not_found).toBe(
      true,
    );
  });
});

describe('markStoredFriendIdNotFound', () => {
  beforeEach(() => setUser());

  const body = (id?: string): SignupBody => ({
    intent: 'rsvp',
    profile: id === undefined ? {} : { steam_account_id: id },
  });

  it('flags the user when the same stored ID was re-sent', () => {
    markStoredFriendIdNotFound(notFound, body('123'));
    expect(useUserStore.getState().currentUser.steam_account_not_found).toBe(
      true,
    );
  });

  it('leaves the user alone when a different ID was typed', () => {
    markStoredFriendIdNotFound(notFound, body('456'));
    expect(
      useUserStore.getState().currentUser.steam_account_not_found,
    ).toBeUndefined();
  });

  it('ignores other error codes', () => {
    markStoredFriendIdNotFound(
      { response: { data: { error: 'x', code: 'steam_lookup_rate_limited' } } },
      body(),
    );
    expect(
      useUserStore.getState().currentUser.steam_account_not_found,
    ).toBeUndefined();
  });

  it('ignores users without a stored ID', () => {
    setUser({ steam_account_id: null });
    markStoredFriendIdNotFound(notFound, body('456'));
    expect(
      useUserStore.getState().currentUser.steam_account_not_found,
    ).toBeUndefined();
  });
});
