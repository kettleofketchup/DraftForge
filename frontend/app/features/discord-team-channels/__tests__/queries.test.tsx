// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import * as api from '../api';
import {
  useChannelAccess,
  useDiscordJob,
  useTeamChannelAction,
  useTeamChannels,
} from '../queries';
import { teamChannelKeys } from '../queryKeys';
import { channels, job } from './fixtures';

vi.mock('../api', () => ({
  getTeamChannels: vi.fn(),
  getTournamentChannelAccess: vi.fn(),
  createTeamChannels: vi.fn(),
  removeTeamChannels: vi.fn(),
  moveTeamPlayers: vi.fn(),
  getDiscordJob: vi.fn(),
}));
const scope = { kind: 'tournament', id: 7 } as const;
function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}
beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as UserType });
});
afterEach(cleanup);

it('gates tournament access with server channel flags, not edit or site-admin access', async () => {
  vi.mocked(api.getTournamentChannelAccess).mockResolvedValue({
    discord_management_enabled: true,
    can_manage_discord_channels: false,
  });
  const { wrapper } = setup();
  const { result } = renderHook(() => useChannelAccess(scope), { wrapper });
  await waitFor(() =>
    expect(api.getTournamentChannelAccess).toHaveBeenCalledWith(7),
  );
  expect(result.current.allowed).toBe(false);
});
it('never queries access or channels anonymously', async () => {
  useUserStore.setState({ currentUser: undefined });
  const { wrapper } = setup();
  const { result } = renderHook(
    () => ({
      access: useChannelAccess(scope),
      channels: useTeamChannels(scope),
    }),
    { wrapper },
  );
  expect(result.current.access.allowed).toBe(false);
  expect(result.current.channels.fetchStatus).toBe('idle');
  expect(api.getTournamentChannelAccess).not.toHaveBeenCalled();
  expect(api.getTeamChannels).not.toHaveBeenCalled();
});
it('uses event access supplied by the event response without querying tournament context', () => {
  const { wrapper } = setup();
  const { result } = renderHook(
    () => useChannelAccess({ kind: 'event', id: 3 }, true),
    { wrapper },
  );
  expect(result.current.allowed).toBe(true);
  expect(api.getTournamentChannelAccess).not.toHaveBeenCalled();
});
it('isolates channel and job caches by viewer', async () => {
  vi.mocked(api.getTeamChannels).mockResolvedValue(channels());
  vi.mocked(api.getDiscordJob).mockResolvedValue(job());
  const { qc, wrapper } = setup();
  const { result } = renderHook(
    () => ({ channels: useTeamChannels(scope), job: useDiscordJob('job') }),
    { wrapper },
  );
  await waitFor(() => expect(result.current.channels.isSuccess).toBe(true));
  await waitFor(() => expect(result.current.job.isSuccess).toBe(true));
  expect(qc.getQueryData(teamChannelKeys.channels(scope, 5))).toEqual(
    channels(),
  );
  expect(qc.getQueryData(teamChannelKeys.job('job', 5))).toEqual(job());
  expect(qc.getQueryData(teamChannelKeys.channels(scope, 9))).toBeUndefined();
});
it.each(['create', 'remove', 'move_to_teams', 'move_to_lobby'] as const)(
  'invalidates only its scope after %s',
  async (action) => {
    vi.mocked(api.createTeamChannels).mockResolvedValue({ job_id: 'job' });
    vi.mocked(api.removeTeamChannels).mockResolvedValue({ job_id: 'job' });
    vi.mocked(api.moveTeamPlayers).mockResolvedValue({ job_id: 'job' });
    const { qc, wrapper } = setup();
    const key = teamChannelKeys.channels(scope, 5);
    const other = teamChannelKeys.channels({ kind: 'event', id: 7 }, 5);
    qc.setQueryData(key, channels());
    qc.setQueryData(other, channels());
    const { result } = renderHook(() => useTeamChannelAction(scope), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync(
        action === 'create'
          ? { action, body: { category_id: '100000000000000001' } }
          : { action },
      );
    });
    expect(qc.getQueryState(key)?.isInvalidated).toBe(true);
    expect(qc.getQueryState(other)?.isInvalidated).toBe(false);
  },
);
