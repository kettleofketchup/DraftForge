// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { apiConnection } from '~/features/api-tokens/__tests__/connectionFixtures';
import { useUserStore } from '~/store/userStore';
import { SurveyDeliverySummary } from '../components/SurveyDeliverySummary';
import { revisionId } from './fixtures';
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { get, post } }));
vi.mock('~/components/organization/hooks/useOrganization', () => ({
  useOrganization: () => ({
    organization: { pk: 7, owner_id: 11, members_viewer_pk: 11 },
  }),
}));
const access = { orgId: 7, viewerPk: 11, canRead: true, canManage: true };
let qc: QueryClient;
let saved = apiConnection();
const deliveryId = '50000000-0000-4000-8000-000000000001';
beforeEach(() => {
  vi.resetAllMocks();
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  saved = apiConnection({
    enabled: true,
    survey_push_enabled: true,
    survey_export_available: true,
    config_version: 9,
  });
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'resolved',
    hasHydrated: true,
  });
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: path.includes('api-connections')
        ? saved
        : {
            deliveries: [
              {
                delivery_id: deliveryId,
                connection_id: saved.id,
                config_version: 2,
                state: 'held',
                reason: 'authority_lost',
              },
            ],
            next_cursor: null,
          },
    }),
  );
  post.mockResolvedValue({ data: { status: 'updated' } });
});
afterEach(() => {
  cleanup();
  qc.clear();
});
function mount() {
  render(
    <QueryClientProvider client={qc}>
      <SurveyDeliverySummary surveyId={revisionId} access={access} />
    </QueryClientProvider>,
  );
}
it('retries with the current saved version, never the stale delivery version', async () => {
  mount();
  const retry = await screen.findByText('Retry after connection repair');
  await waitFor(() => expect(retry).not.toBeDisabled());
  fireEvent.click(retry);
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      `/surveys/${revisionId}/deliveries/${deliveryId}/resume/`,
      { expected_config_version: 9 },
      expect.anything(),
    ),
  );
  await screen.findByText('Retry queued; delivery is not yet confirmed.');
});
it('shows unavailable storage and cannot enable a retry', async () => {
  saved = { ...saved, survey_export_available: false };
  mount();
  const retry = await screen.findByText('Retry after connection repair');
  await screen.findByText(/Survey export unavailable/);
  expect(retry).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});
it('does not report success on destination or version conflict and refreshes the connection', async () => {
  post.mockRejectedValue({
    response: {
      status: 409,
      data: {
        code: 'configuration_changed',
        private_remote_data: 'NEVER_SHOW',
      },
    },
  });
  mount();
  const retry = await screen.findByText('Retry after connection repair');
  await waitFor(() => expect(retry).not.toBeDisabled());
  fireEvent.click(retry);
  await screen.findByText(/Retry was not queued/);
  expect(screen.queryByText(/NEVER_SHOW/)).toBeNull();
  expect(screen.queryByText(/Retry queued;/)).toBeNull();
  await waitFor(() =>
    expect(
      get.mock.calls.filter(([path]) => path.includes('api-connections')),
    ).toHaveLength(2),
  );
});
