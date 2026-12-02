// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import {
  bindSurveyQueryHygiene,
  usePendingSurveys,
  useSaveSurveyDraft,
  useSubmitSurvey,
} from '../queries';
import { surveyKeys } from '../queryKeys';
import { invitation, invitationId, revisionId } from './fixtures';
const { get, put, post } = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: { get, put, post } }));
let qc: QueryClient;
let unbind: () => void;
beforeEach(() => {
  vi.resetAllMocks();
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'resolved',
    hasHydrated: true,
  });
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  unbind = bindSurveyQueryHygiene(qc);
});
afterEach(() => {
  cleanup();
  unbind();
  qc.clear();
});
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={qc}>{children}</QueryClientProvider>
);
it('never fetches while logged out', () => {
  renderHook(() => usePendingSurveys(null), { wrapper });
  expect(get).not.toHaveBeenCalled();
});
it('refreshes pending and invitation data after submission', async () => {
  qc.setQueryData(surveyKeys.pending(11), [invitation()]);
  qc.setQueryData(surveyKeys.invitation(11, invitationId), invitation());
  post.mockResolvedValue({ data: { status: 'submitted' } });
  const { result } = renderHook(() => useSubmitSurvey(11, invitationId), {
    wrapper,
  });
  await act(() =>
    result.current.mutateAsync({
      revision_id: revisionId,
      answers: {},
      confirmed: true,
    }),
  );
  expect(qc.getQueryData(surveyKeys.pending(11))).toEqual([]);
  expect(
    qc.getQueryState(surveyKeys.invitation(11, invitationId))?.isInvalidated,
  ).toBe(true);
  expect(
    qc.getQueryData(surveyKeys.invitation(11, invitationId)),
  ).toMatchObject({ submitted: true, can_respond: false, draft: null });
});
it('cancels old queries and drops private data on an account switch, including late fetches', async () => {
  let finish!: (data: { data: unknown }) => void;
  get.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  renderHook(() => usePendingSurveys(11), { wrapper });
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  act(() => useUserStore.setState({ currentUser: { pk: 22 } as UserType }));
  await act(async () => {
    finish({ data: [invitation()] });
  });
  expect(qc.getQueriesData({ queryKey: surveyKeys.viewer(11) })).toEqual([]);
});
it('late draft saves do not recreate the former viewer cache or retain mutation answers', async () => {
  let finish!: (data: { data: unknown }) => void;
  put.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const { result } = renderHook(() => useSaveSurveyDraft(11, invitationId), {
    wrapper,
  });
  let pending!: Promise<unknown>;
  act(() => {
    pending = result.current
      .mutateAsync({ revision_id: revisionId, answers: {} })
      .catch(() => undefined);
  });
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  act(() => useUserStore.getState().clearUser());
  await act(async () => {
    finish({ data: { revision_id: revisionId, answers: {}, version: 1 } });
    await pending;
  });
  expect(qc.getQueriesData({ queryKey: surveyKeys.viewer(11) })).toEqual([]);
  expect(qc.getMutationCache().getAll()).toEqual([]);
});
