// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { useTournamentDiscordAccess } from '../access';
import * as api from '../api';

vi.mock('../api', () => ({
  getTeamChannels: vi.fn(),
  getTournamentChannelAccess: vi.fn(),
  createTeamChannels: vi.fn(),
  removeTeamChannels: vi.fn(),
  moveTeamPlayers: vi.fn(),
  getDiscordJob: vi.fn(),
}));

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}
beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({
    currentUser: { pk: 5 } as UserType,
    currentUserStatus: 'resolved',
  });
});
afterEach(cleanup);

it.each([true, false])(
  'follows the viewer flag (%s) and is pending until it loads',
  async (flag) => {
    vi.mocked(api.getTournamentChannelAccess).mockResolvedValue({
      discord_management_enabled: true,
      can_manage_discord_channels: flag,
    });
    const { result } = renderHook(() => useTournamentDiscordAccess(7), {
      wrapper,
    });
    expect(result.current).toEqual({ allowed: false, pending: true });
    await waitFor(() => expect(result.current.pending).toBe(false));
    expect(result.current.allowed).toBe(flag);
    expect(api.getTournamentChannelAccess).toHaveBeenCalledWith(7);
  },
);

it('settles as denied when the access request fails', async () => {
  vi.mocked(api.getTournamentChannelAccess).mockRejectedValue(new Error('x'));
  const { result } = renderHook(() => useTournamentDiscordAccess(7), {
    wrapper,
  });
  await waitFor(() => expect(result.current.pending).toBe(false));
  expect(result.current.allowed).toBe(false);
});

it('is denied for a resolved anonymous viewer and never queries', () => {
  useUserStore.setState({
    currentUser: undefined,
    currentUserStatus: 'resolved',
  });
  const { result } = renderHook(() => useTournamentDiscordAccess(7), {
    wrapper,
  });
  expect(result.current).toEqual({ allowed: false, pending: false });
  expect(api.getTournamentChannelAccess).not.toHaveBeenCalled();
});

it('is pending until the tournament is known', () => {
  const { result } = renderHook(() => useTournamentDiscordAccess(undefined), {
    wrapper,
  });
  expect(result.current).toEqual({ allowed: false, pending: true });
  expect(api.getTournamentChannelAccess).not.toHaveBeenCalled();
});

describe('while the current user is unresolved', () => {
  it.each(['unknown', 'loading'] as const)(
    'is pending with status %s and does not query',
    (status) => {
      useUserStore.setState({
        currentUser: {} as UserType,
        currentUserStatus: status,
      });
      const { result } = renderHook(() => useTournamentDiscordAccess(7), {
        wrapper,
      });
      expect(result.current).toEqual({ allowed: false, pending: true });
      expect(api.getTournamentChannelAccess).not.toHaveBeenCalled();
    },
  );

  it.each([
    ['allows roster staff', true],
    ['denies a member', false],
  ])('%s once the user resolves', async (_label, flag) => {
    vi.mocked(api.getTournamentChannelAccess).mockResolvedValue({
      discord_management_enabled: true,
      can_manage_discord_channels: flag,
    });
    useUserStore.setState({
      currentUser: {} as UserType,
      currentUserStatus: 'loading',
    });
    const { result } = renderHook(() => useTournamentDiscordAccess(7), {
      wrapper,
    });
    expect(result.current.pending).toBe(true);
    act(() =>
      useUserStore.setState({
        currentUser: { pk: 5 } as UserType,
        currentUserStatus: 'resolved',
      }),
    );
    expect(result.current.pending).toBe(true);
    await waitFor(() => expect(result.current.pending).toBe(false));
    expect(result.current.allowed).toBe(flag);
  });

  it('denies once the user resolves as anonymous', () => {
    useUserStore.setState({
      currentUser: {} as UserType,
      currentUserStatus: 'loading',
    });
    const { result } = renderHook(() => useTournamentDiscordAccess(7), {
      wrapper,
    });
    expect(result.current.pending).toBe(true);
    act(() => useUserStore.setState({ currentUserStatus: 'resolved' }));
    expect(result.current).toEqual({ allowed: false, pending: false });
    expect(api.getTournamentChannelAccess).not.toHaveBeenCalled();
  });
});
