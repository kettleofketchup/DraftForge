// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  USER_SEARCH_DEBOUNCE_MS,
  USER_SEARCH_MIN_LENGTH,
} from '~/lib/userSearch';
import { useUserStore } from '~/store/userStore';
import { getEligibleUsers } from '../api';
import { useEligibleUsers, type UseEligibleUsersOptions } from '../queries';
import { eligibleUser } from './fixtures';

vi.mock('../api', () => ({ getEligibleUsers: vi.fn() }));

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

function renderSearch(q: string, opts: UseEligibleUsersOptions) {
  return renderHook(
    ({ q, opts }: { q: string; opts: UseEligibleUsersOptions }) =>
      useEligibleUsers(7, q, opts),
    { wrapper, initialProps: { q, opts } },
  );
}

async function settle() {
  await act(async () => {
    vi.advanceTimersByTime(USER_SEARCH_DEBOUNCE_MS + 10);
  });
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(getEligibleUsers).mockResolvedValue({
    mode: 'search',
    results: [eligibleUser(30)],
  });
});
afterEach(() => vi.useRealTimers());

describe('useEligibleUsers', () => {
  it('is too-short below the minimum and sends nothing', async () => {
    const short = 'a'.repeat(USER_SEARCH_MIN_LENGTH - 1);
    const { result } = renderSearch(short, { mode: 'search', enabled: true });
    await settle();
    expect(result.current.status).toBe('too-short');
    expect(getEligibleUsers).not.toHaveBeenCalled();
  });

  it('debounces search mode into one request for the settled term', async () => {
    const { result, rerender } = renderSearch('', {
      mode: 'search',
      enabled: true,
    });
    const opts = { mode: 'search' as const, enabled: true };
    rerender({ q: 'al', opts });
    rerender({ q: 'ali', opts });
    rerender({ q: 'alic', opts });
    expect(result.current.status).toBe('searching');
    expect(getEligibleUsers).not.toHaveBeenCalled();
    await settle();
    await waitFor(() => expect(result.current.status).toBe('done'));
    expect(getEligibleUsers).toHaveBeenCalledTimes(1);
    expect(vi.mocked(getEligibleUsers).mock.calls[0].slice(0, 2)).toEqual([
      7,
      'alic',
    ]);
    expect(result.current.results.map((u) => u.pk)).toEqual([30]);
  });

  it('sends no request when the viewer cannot pick', async () => {
    const { result } = renderSearch('alice', {
      mode: 'search',
      enabled: false,
    });
    await settle();
    expect(getEligibleUsers).not.toHaveBeenCalled();
    expect(result.current.results).toEqual([]);
  });

  it('exact mode looks up only on Enter, once, never while typing', async () => {
    vi.mocked(getEligibleUsers).mockResolvedValue({
      mode: 'exact',
      results: [eligibleUser(31)],
    });
    const opts = { mode: 'exact' as const, enabled: true };
    const { result, rerender } = renderSearch('', opts);
    for (const q of ['al', 'ali', 'alice']) rerender({ q, opts });
    await settle();
    expect(getEligibleUsers).not.toHaveBeenCalled();

    act(() => result.current.lookup());
    await waitFor(() => expect(result.current.results).toHaveLength(1));
    expect(getEligibleUsers).toHaveBeenCalledTimes(1);
    expect(vi.mocked(getEligibleUsers).mock.calls[0][1]).toBe('alice');
    expect(result.current.mode).toBe('exact');

    rerender({ q: 'alice2', opts });
    await settle();
    expect(getEligibleUsers).toHaveBeenCalledTimes(1);
  });

  it('reports the server mode so the picker can switch to exact', async () => {
    vi.mocked(getEligibleUsers).mockResolvedValue({
      mode: 'exact',
      results: [],
    });
    const { result } = renderSearch('alice', {
      mode: 'search',
      enabled: true,
    });
    await settle();
    await waitFor(() => expect(result.current.mode).toBe('exact'));
  });
});
