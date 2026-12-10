// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { discordKeys } from '~/components/discord/queryKeys';
import type { UserType } from '~/components/user/types';
import { discordPermissionKeys } from '~/features/discord-permissions/queryKeys';
import { useUserStore } from '~/store/userStore';
import * as api from '../api';
import {
  useAddCategory,
  useIncludeChannel,
  useRemoveCategory,
  useResetServerManagement,
  useServerManagement,
  useSetDfRole,
  useSyncNow,
  useUpdateServerManagement,
} from '../queries';
import { serverManagementKeys } from '../queryKeys';
import { config, syncState } from './fixtures';

vi.mock('../api', () => ({
  getServerManagement: vi.fn(),
  updateServerManagement: vi.fn(),
  setDfRole: vi.fn(),
  addCategory: vi.fn(),
  removeCategory: vi.fn(),
  includeChannel: vi.fn(),
  syncServerManagement: vi.fn(),
  resetServerManagement: vi.fn(),
}));

const VIEWER = 5;
const ORG = 7;
const GUILD = '100000000000000001';
const CHECKS = discordPermissionKeys.management(VIEWER, ORG, GUILD, null);
const OTHER_VIEWER_CHECKS = discordPermissionKeys.management(
  9,
  ORG,
  null,
  null,
);
const OTHER_ORG_CHECKS = discordPermissionKeys.management(
  VIEWER,
  8,
  GUILD,
  null,
);
const ORG_SCOPE = discordPermissionKeys.draft(
  VIEWER,
  { kind: 'org', orgId: ORG, guildId: GUILD },
  [],
);

function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  for (const key of [
    CHECKS,
    OTHER_VIEWER_CHECKS,
    OTHER_ORG_CHECKS,
    ORG_SCOPE,
    discordKeys.roles(ORG),
    discordKeys.channels(ORG),
  ])
    qc.setQueryData(key, { checks: [] });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}

const invalidated = (qc: QueryClient, key: readonly unknown[]) =>
  qc.getQueryState(key)?.isInvalidated ?? false;

beforeEach(() => {
  useUserStore.setState({
    currentUser: { pk: VIEWER, username: 'viewer' } as UserType,
  });
  vi.mocked(api.getServerManagement).mockResolvedValue(config());
});

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
});

describe('serverManagementKeys', () => {
  it('carries the viewer in config keys', () => {
    expect(serverManagementKeys.config(ORG, VIEWER)).toEqual([
      'discordServerManagement',
      'config',
      ORG,
      VIEWER,
    ]);
  });
});

type MutationCase = {
  name: string;
  lists: boolean;
  run: (wrapper: (p: { children: ReactNode }) => ReactNode) => Promise<void>;
};

async function mutate<T>(
  hook: () => { mutateAsync: (vars: T) => Promise<unknown> },
  vars: T,
  wrapper: (p: { children: ReactNode }) => ReactNode,
) {
  const { result } = renderHook(hook, { wrapper });
  await act(() => result.current.mutateAsync(vars));
}

const CASES: MutationCase[] = [
  {
    name: 'update',
    lists: false,
    run: (w) =>
      mutate(() => useUpdateServerManagement(ORG), { enabled: true }, w),
  },
  {
    name: 'set role',
    lists: true,
    run: (w) =>
      mutate(
        () => useSetDfRole(ORG),
        {
          which: 'admin',
          mode: 'create',
          role_id: null,
          clear_permissions: false,
          confirm: false,
        },
        w,
      ),
  },
  {
    name: 'add category',
    lists: true,
    run: (w) =>
      mutate(
        () => useAddCategory(ORG),
        { mode: 'create', name: 'Cat', channel_id: null, confirm: false },
        w,
      ),
  },
  {
    name: 'remove category',
    lists: true,
    run: (w) => mutate(() => useRemoveCategory(ORG), { categoryPk: 1 }, w),
  },
  {
    name: 'include channel',
    lists: true,
    run: (w) =>
      mutate(
        () => useIncludeChannel(ORG),
        { categoryPk: 1, body: { channel_id: '100000000000000005' } },
        w,
      ),
  },
  {
    name: 'sync now',
    lists: false,
    run: (w) => mutate(() => useSyncNow(ORG), undefined, w),
  },
  {
    name: 'reset',
    lists: true,
    run: (w) => mutate(() => useResetServerManagement(ORG), undefined, w),
  },
];

describe('mutations', () => {
  beforeEach(() => {
    for (const fn of [
      api.updateServerManagement,
      api.setDfRole,
      api.addCategory,
      api.removeCategory,
      api.includeChannel,
      api.resetServerManagement,
    ])
      vi.mocked(fn).mockResolvedValue(config());
    vi.mocked(api.syncServerManagement).mockResolvedValue({
      sync_state: 'queued',
    });
  });

  it.each(CASES)(
    '$name invalidates config and this org’s management checks only',
    async ({ run, lists }) => {
      const { qc, wrapper } = setup();
      renderHook(() => useServerManagement(ORG, true), { wrapper });
      await waitFor(() =>
        expect(api.getServerManagement).toHaveBeenCalledTimes(1),
      );

      await run(wrapper);

      await waitFor(() =>
        expect(api.getServerManagement).toHaveBeenCalledTimes(2),
      );
      expect(invalidated(qc, CHECKS)).toBe(true);
      expect(invalidated(qc, OTHER_VIEWER_CHECKS)).toBe(true);
      expect(invalidated(qc, OTHER_ORG_CHECKS)).toBe(false);
      expect(invalidated(qc, ORG_SCOPE)).toBe(false);
      expect(invalidated(qc, discordKeys.roles(ORG))).toBe(lists);
      expect(invalidated(qc, discordKeys.channels(ORG))).toBe(lists);
    },
  );
});

describe('polling', () => {
  it('useServerManagement polls every 5s while queued or running and stops on ok', async () => {
    vi.useFakeTimers();
    vi.mocked(api.getServerManagement)
      .mockResolvedValueOnce(syncState('queued'))
      .mockResolvedValueOnce(syncState('running'))
      .mockResolvedValue(syncState('ok'));
    const { wrapper } = setup();
    renderHook(() => useServerManagement(ORG, true), { wrapper });
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(api.getServerManagement).toHaveBeenCalledTimes(1);

    await act(() => vi.advanceTimersByTimeAsync(4_900));
    expect(api.getServerManagement).toHaveBeenCalledTimes(1);
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(api.getServerManagement).toHaveBeenCalledTimes(2);
    await act(() => vi.advanceTimersByTimeAsync(5_000));
    expect(api.getServerManagement).toHaveBeenCalledTimes(3);
    await act(() => vi.advanceTimersByTimeAsync(20_000));
    expect(api.getServerManagement).toHaveBeenCalledTimes(3);
  });
});
