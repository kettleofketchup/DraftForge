// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import {
  getMembershipSync,
  patchMembershipSync,
  reconcileMembershipSync,
} from '../api';
import {
  useMembershipSyncStatus,
  useReconcileMembershipSync,
  useSetMembershipSync,
} from '../queries';
import { membershipSyncKeys } from '../queryKeys';
import { status } from './fixtures';

vi.mock('../api', () => ({
  getMembershipSync: vi.fn(),
  patchMembershipSync: vi.fn(),
  reconcileMembershipSync: vi.fn(),
}));
const healthy = {
  ...status,
  enabled: true,
  state: 'healthy' as const,
  last_success_at: '2026-11-30T00:00:00Z',
};
function setup() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}
beforeEach(() => {
  vi.resetAllMocks();
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    value: 'visible',
  });
  useUserStore.setState({ currentUser: { pk: 11 } as never });
  vi.mocked(getMembershipSync).mockResolvedValue(status);
});
afterEach(() => vi.useRealTimers());

describe('membership sync queries', () => {
  it.each(['set', 'reconcile'] as const)(
    '%s invalidates status and member keys on success',
    async (operation) => {
      const { qc, wrapper } = setup();
      const keys = [
        membershipSyncKeys.status(7, 11),
        ['organization', 7],
        ['organization', 7, 'users'],
        ['organizations'],
        ['user', 11],
        ['userProfile', 11],
      ];
      keys.forEach((key) =>
        qc.setQueryData(key, key === keys[0] ? status : {}),
      );
      vi.mocked(patchMembershipSync).mockResolvedValue(healthy);
      vi.mocked(reconcileMembershipSync).mockResolvedValue(healthy);
      const { result } = renderHook(
        () => ({
          set: useSetMembershipSync(7),
          reconcile: useReconcileMembershipSync(7),
        }),
        { wrapper },
      );
      await act(async () => {
        if (operation === 'set')
          await result.current.set.mutateAsync({
            enabled: true,
            expected_generation: 3,
          });
        else
          await result.current.reconcile.mutateAsync({
            expected_generation: 3,
          });
      });
      keys.forEach((key) =>
        expect(qc.getQueryState(key)?.isInvalidated).toBe(true),
      );
    },
  );
  it('poll completion invalidates member caches only when successful observations change', async () => {
    const { qc, wrapper } = setup();
    qc.setQueryData(['organization', 7, 'users'], []);
    const { result } = renderHook(
      () => useMembershipSyncStatus(7, { enabled: true }),
      { wrapper },
    );
    await waitFor(() => expect(result.current.data).toEqual(status));
    expect(qc.getQueryState(['organization', 7, 'users'])?.isInvalidated).toBe(
      false,
    );
    vi.mocked(getMembershipSync).mockResolvedValue(healthy);
    await act(async () => {
      await result.current.refetch();
    });
    await waitFor(() =>
      expect(
        qc.getQueryState(['organization', 7, 'users'])?.isInvalidated,
      ).toBe(true),
    );
  });
  it.each([
    { enabled: false, state: 'pending' as const },
    { enabled: false, state: 'syncing' as const },
    { enabled: true, state: 'healthy' as const },
  ])(
    'polls only while visible and permitted ($state); stops on unmount',
    async (sync) => {
      vi.useFakeTimers();
      const { qc, wrapper } = setup();
      qc.setQueryData(membershipSyncKeys.status(7, 11), { ...status, ...sync });
      vi.mocked(getMembershipSync).mockResolvedValue({ ...status, ...sync });
      const hook = renderHook(
        ({ enabled }) => useMembershipSyncStatus(7, { enabled }),
        { wrapper, initialProps: { enabled: true } },
      );
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });
      expect(getMembershipSync).toHaveBeenCalledTimes(2);
      Object.defineProperty(document, 'visibilityState', {
        configurable: true,
        value: 'hidden',
      });
      act(() => document.dispatchEvent(new Event('visibilitychange')));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(10000);
      });
      expect(getMembershipSync).toHaveBeenCalledTimes(2);
      Object.defineProperty(document, 'visibilityState', {
        configurable: true,
        value: 'visible',
      });
      act(() => document.dispatchEvent(new Event('visibilitychange')));
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });
      expect(getMembershipSync).toHaveBeenCalledTimes(3);
      hook.rerender({ enabled: false });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(10000);
      });
      expect(getMembershipSync).toHaveBeenCalledTimes(3);
      hook.rerender({ enabled: true });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5100);
      });
      expect(getMembershipSync).toHaveBeenCalledTimes(5);
      hook.unmount();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(10000);
      });
      expect(getMembershipSync).toHaveBeenCalledTimes(5);
      qc.clear();
    },
  );
  it('does not poll a disabled idle sync', async () => {
    vi.useFakeTimers();
    const { qc, wrapper } = setup();
    const { unmount } = renderHook(
      () => useMembershipSyncStatus(7, { enabled: true }),
      { wrapper },
    );
    await act(async () => {
      await vi.advanceTimersByTimeAsync(20000);
    });
    expect(getMembershipSync).toHaveBeenCalledTimes(1);
    unmount();
    qc.clear();
  });
});
