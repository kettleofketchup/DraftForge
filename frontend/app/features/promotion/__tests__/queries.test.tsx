// @vitest-environment jsdom
import {
  QueryClient,
  QueryClientProvider,
  focusManager,
} from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { contributionsKeys, standingKeys } from '~/features/org-features';
import { makeOrgFeatureAccess } from '~/features/org-features/__tests__/makeOrgFeatureAccess';
import { getCandidates, sendPromo, undoPromoSend } from '../api';
import {
  CANDIDATE_POLL_MS,
  useCandidates,
  useSendPromo,
  useUndoPromoSend,
} from '../queries';
import {
  DEFAULT_CANDIDATE_FILTERS,
  type CandidateFilters,
  type CandidatesResponse,
} from '../schemas';
import { SYNC_CONFIGURED, candidateRow, candidatesResponse } from './fixtures';

vi.mock('../api', () => ({
  getCandidates: vi.fn(),
  sendPromo: vi.fn(),
  undoPromoSend: vi.fn(),
}));

const access = makeOrgFeatureAccess({
  viewerPk: 5,
  canUsePromotion: true,
  canViewContributions: true,
});

const LEADERBOARD = contributionsKeys.leaderboard(1, 5, 'all');
const STANDING = standingKeys.leaderboard(
  1,
  5,
  'contribution',
  'points',
  'all',
);

function setup(): {
  qc: QueryClient;
  wrapper: (props: { children: ReactNode }) => ReactNode;
} {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: 30_000 } },
  });
  qc.setQueryData(LEADERBOARD, { total: 120 });
  qc.setQueryData(STANDING, { total: 120 });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return { qc, wrapper };
}

let unmountCandidates: (() => void) | null = null;

afterEach(() => {
  unmountCandidates?.();
  unmountCandidates = null;
  vi.mocked(getCandidates).mockReset();
  vi.mocked(sendPromo).mockReset();
  vi.mocked(undoPromoSend).mockReset();
  vi.useRealTimers();
  focusManager.setFocused(undefined);
});

describe('candidate refresh', () => {
  function renderCandidates(): void {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { unmount } = renderHook(
      () => useCandidates(1, access, 9, DEFAULT_CANDIDATE_FILTERS),
      { wrapper },
    );
    unmountCandidates = unmount;
  }

  async function settle(calls: number): Promise<void> {
    await waitFor(() => expect(getCandidates).toHaveBeenCalledTimes(calls));
  }

  it('polls every 30 seconds while visible when the integration is configured', async () => {
    expect(CANDIDATE_POLL_MS).toBe(30_000);
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    focusManager.setFocused(true);
    vi.mocked(getCandidates).mockResolvedValue(
      candidatesResponse([candidateRow()], { contact_sync: SYNC_CONFIGURED }),
    );
    renderCandidates();
    await settle(1);
    await act(async () => {
      vi.advanceTimersByTime(CANDIDATE_POLL_MS - 1);
    });
    expect(getCandidates).toHaveBeenCalledTimes(1);
    await act(async () => {
      vi.advanceTimersByTime(1);
    });
    await settle(2);
  });

  it('does not poll while the page is hidden, and refetches on focus', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    focusManager.setFocused(true);
    vi.mocked(getCandidates).mockResolvedValue(
      candidatesResponse([candidateRow()], { contact_sync: SYNC_CONFIGURED }),
    );
    renderCandidates();
    await settle(1);
    act(() => focusManager.setFocused(false));
    await act(async () => {
      vi.advanceTimersByTime(CANDIDATE_POLL_MS * 3);
    });
    expect(getCandidates).toHaveBeenCalledTimes(1);
    await act(async () => {
      focusManager.setFocused(true);
    });
    await settle(2);
  });

  it('does not poll for an org without the integration', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    focusManager.setFocused(true);
    vi.mocked(getCandidates).mockResolvedValue(
      candidatesResponse([candidateRow()]),
    );
    renderCandidates();
    await settle(1);
    await act(async () => {
      vi.advanceTimersByTime(CANDIDATE_POLL_MS * 3);
    });
    expect(getCandidates).toHaveBeenCalledTimes(1);
  });
});

describe('candidate scope', () => {
  interface Scope {
    orgId: number;
    viewerPk: number;
    eventId: number;
    filters: CandidateFilters;
  }

  const ALL_MEMBERS: CandidateFilters = {
    ...DEFAULT_CANDIDATE_FILTERS,
    source: 'all',
  };
  const START: Scope = {
    orgId: 1,
    viewerPk: 5,
    eventId: 9,
    filters: ALL_MEMBERS,
  };
  const member = candidateRow({ user_pk: 42, username: 'ana' });

  function deferred<T>(): {
    promise: Promise<T>;
    resolve: (value: T) => void;
  } {
    let resolve!: (value: T) => void;
    const promise = new Promise<T>((res) => {
      resolve = res;
    });
    return { promise, resolve };
  }

  async function renderScoped() {
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    vi.mocked(getCandidates).mockResolvedValueOnce(
      candidatesResponse([member]),
    );
    const hook = renderHook(
      ({ orgId, viewerPk, eventId, filters }: Scope) =>
        useCandidates(
          orgId,
          makeOrgFeatureAccess({ viewerPk, canUsePromotion: true }),
          eventId,
          filters,
        ),
      { wrapper, initialProps: START },
    );
    unmountCandidates = hook.unmount;
    await waitFor(() =>
      expect(hook.result.current.data?.rows).toEqual([member]),
    );
    return hook;
  }

  it.each<[string, Partial<Scope>, [number, number]]>([
    ['org', { orgId: 2 }, [2, 9]],
    ['viewer', { viewerPk: 6 }, [1, 9]],
    ['event', { eventId: 10 }, [1, 10]],
  ])(
    'does not show cached All members after the %s changes',
    async (_label, change, [orgId, eventId]) => {
      const hook = await renderScoped();
      const next = deferred<CandidatesResponse>();
      vi.mocked(getCandidates).mockReturnValueOnce(next.promise);

      hook.rerender({ ...START, ...change });

      await waitFor(() => expect(getCandidates).toHaveBeenCalledTimes(2));
      expect(getCandidates).toHaveBeenLastCalledWith(
        orgId,
        eventId,
        ALL_MEMBERS,
      );
      expect(hook.result.current.data).toBeUndefined();
      expect(hook.result.current.isPlaceholderData).toBe(false);

      const other = candidateRow({ user_pk: 77, username: 'bo' });
      await act(async () => {
        next.resolve(candidatesResponse([other]));
      });
      await waitFor(() =>
        expect(hook.result.current.data?.rows).toEqual([other]),
      );
    },
  );

  it('keeps the previous rows only as a placeholder while a filter changes in the same scope', async () => {
    const hook = await renderScoped();
    const next = deferred<CandidatesResponse>();
    vi.mocked(getCandidates).mockReturnValueOnce(next.promise);

    hook.rerender({ ...START, filters: { ...ALL_MEMBERS, q: 'an' } });

    await waitFor(() => expect(getCandidates).toHaveBeenCalledTimes(2));
    expect(getCandidates).toHaveBeenLastCalledWith(1, 9, {
      ...ALL_MEMBERS,
      q: 'an',
    });
    expect(hook.result.current.isPlaceholderData).toBe(true);
    expect(hook.result.current.data?.rows).toEqual([member]);

    await act(async () => {
      next.resolve(candidatesResponse([]));
    });
    await waitFor(() => expect(hook.result.current.data?.rows).toEqual([]));
    expect(hook.result.current.isPlaceholderData).toBe(false);
  });
});

describe('promotion mutations', () => {
  it('marks cached contributions stale after a send', async () => {
    vi.mocked(sendPromo).mockResolvedValue({
      id: 77,
      earns_points: true,
      points_awarded: 5,
      sent_at: '2026-11-14T00:00:00Z',
      writeback: { state: 'pending', reason: null, delivery_id: 'd-77' },
    });
    const { qc, wrapper } = setup();
    const { result } = renderHook(() => useSendPromo(1, access, 9), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync({
        template_id: 3,
        recipient_id: 42,
        text: 'Hi',
      });
    });
    await waitFor(() => {
      expect(qc.getQueryState(LEADERBOARD)?.isInvalidated).toBe(true);
      expect(qc.getQueryState(STANDING)?.isInvalidated).toBe(true);
    });
  });

  it('marks cached contributions stale after an undo', async () => {
    vi.mocked(undoPromoSend).mockResolvedValue({
      writeback: { state: 'pending', reason: null, delivery_id: 'd-77' },
    });
    const { qc, wrapper } = setup();
    const { result } = renderHook(() => useUndoPromoSend(1, access), {
      wrapper,
    });
    await act(async () => {
      await result.current.mutateAsync(77);
    });
    await waitFor(() => {
      expect(qc.getQueryState(LEADERBOARD)?.isInvalidated).toBe(true);
      expect(qc.getQueryState(STANDING)?.isInvalidated).toBe(true);
    });
  });
});
