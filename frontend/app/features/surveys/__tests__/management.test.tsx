// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { getEventSurveys, resumeSurveyExport } from '../api';
import { useEventSurveys, useSetSurveySelection } from '../managementQueries';
import { bindSurveyQueryHygiene } from '../queries';
import { surveyKeys } from '../queryKeys';
const { get, put, post } = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: { get, put, post } }));
const access = { orgId: 7, viewerPk: 11, canRead: true, canManage: true };
const event = {
  event_id: 3,
  template_ids: [],
  selection_editable: true,
  selection_lock_reason: null,
  surveys: [],
};
let qc: QueryClient;
let unbind: () => void;
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={qc}>{children}</QueryClientProvider>
);
beforeEach(() => {
  vi.resetAllMocks();
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'resolved',
    hasHydrated: true,
  });
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  unbind = bindSurveyQueryHygiene(qc);
  get.mockResolvedValue({ data: event });
});
afterEach(() => {
  cleanup();
  unbind();
  qc.clear();
});
it('parses private event selection and rejects unexpected identity fields', async () => {
  expect(await getEventSurveys(3)).toEqual(event);
  expect(get).toHaveBeenCalledWith(
    '/surveys/events/3/',
    expect.objectContaining({ sensitiveData: true }),
  );
  get.mockResolvedValue({ data: { ...event, respondent: 11 } });
  await expect(getEventSurveys(3)).rejects.toThrow();
});
it('refreshes pending respondent access after changing event selection', async () => {
  qc.setQueryData(surveyKeys.pending(11), []);
  put.mockResolvedValue({ data: event });
  const { result } = renderHook(() => useSetSurveySelection(3, access), {
    wrapper,
  });
  await act(async () => {
    await result.current.mutateAsync({ template_ids: [] });
  });
  expect(qc.getQueryState(surveyKeys.pending(11))?.isInvalidated).toBe(true);
});
it('never requests disabled or host-only management data', () => {
  renderHook(() => useEventSurveys(3, access, false), { wrapper });
  renderHook(
    () => useEventSurveys(3, { ...access, canRead: false, canManage: false }),
    { wrapper },
  );
  expect(get).not.toHaveBeenCalled();
});
it('refreshes authoritative selection on a delivery conflict without reporting success', async () => {
  const conflict = new Error('delivery_started');
  put.mockRejectedValue(conflict);
  const { result } = renderHook(
    () => ({
      query: useEventSurveys(3, access),
      mutation: useSetSurveySelection(3, access),
    }),
    { wrapper },
  );
  await waitFor(() => expect(result.current.query.isSuccess).toBe(true));
  await act(async () => {
    await expect(
      result.current.mutation.mutateAsync({ template_ids: [] }),
    ).rejects.toBe(conflict);
  });
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
});
it('refuses mutations after viewer changes and never recreates old results', async () => {
  const { result } = renderHook(() => useSetSurveySelection(3, access), {
    wrapper,
  });
  act(() => useUserStore.setState({ currentUser: { pk: 22 } as UserType }));
  await act(async () => {
    await expect(
      result.current.mutateAsync({ template_ids: [] }),
    ).rejects.toThrow();
  });
  expect(put).not.toHaveBeenCalled();
});
it('rejects a late mutation after switching away and back to the same viewer', async () => {
  let finish!: (value: unknown) => void;
  put.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const { result } = renderHook(() => useSetSurveySelection(3, access), {
    wrapper,
  });
  let pending!: Promise<unknown>;
  act(() => {
    pending = result.current.mutateAsync({ template_ids: [] });
  });
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  act(() => {
    useUserStore.setState({ currentUser: { pk: 22 } as UserType });
    useUserStore.setState({ currentUser: { pk: 11 } as UserType });
  });
  await act(async () => {
    finish({ data: event });
    await expect(pending).rejects.toThrow('Survey access changed');
  });
});
it('recovery sends the explicit current config version', async () => {
  post.mockResolvedValue({ data: { status: 'updated' } });
  await resumeSurveyExport('survey', 'delivery', {
    expected_config_version: 9,
  });
  expect(post).toHaveBeenCalledWith(
    '/surveys/survey/deliveries/delivery/resume/',
    { expected_config_version: 9 },
    expect.objectContaining({ sensitiveData: true }),
  );
});
