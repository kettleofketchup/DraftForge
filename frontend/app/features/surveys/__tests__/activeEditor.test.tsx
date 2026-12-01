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
import { useUserStore } from '~/store/userStore';
import type { SurveyInstanceResult } from '../api.generated';
import { ActiveSurveyEditor } from '../components/ActiveSurveyEditor';
import { invitation, revisionId } from './fixtures';
const { post, patch } = vi.hoisted(() => ({ post: vi.fn(), patch: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: { post, patch } }));
const access = { orgId: 7, viewerPk: 11, canRead: true, canManage: true };
const survey: SurveyInstanceResult = {
  id: revisionId,
  template_id: revisionId,
  event_name: 'Event',
  template_title: 'Feedback',
  revision_id: revisionId,
  questionnaire: invitation().questionnaire,
  state: 'open',
  selection_active: true,
  future_invitations: true,
};
let qc: QueryClient;
beforeEach(() => {
  vi.resetAllMocks();
  qc = new QueryClient();
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'resolved',
    hasHydrated: true,
  });
  post.mockResolvedValue({ data: survey });
  patch.mockResolvedValue({ data: survey });
});
afterEach(() => {
  cleanup();
  qc.clear();
});
function mount(canManage = true) {
  return render(
    <QueryClientProvider client={qc}>
      <ActiveSurveyEditor survey={survey} access={{ ...access, canManage }} />
    </QueryClientProvider>,
  );
}
it('does not expose mutations to staff', () => {
  const view = mount(false);
  expect(view.container.textContent).toBe('');
});
it('publishes active changes only after confirmation with expected original revision', async () => {
  mount();
  fireEvent.click(screen.getByText('Edit active revision'));
  fireEvent.change(screen.getByTestId('survey-template-title'), {
    target: { value: 'Revised event questionnaire' },
  });
  fireEvent.click(screen.getByText('Publish active revision'));
  expect(post).not.toHaveBeenCalled();
  expect(
    screen.getByText(/Submitted responses keep their revision/),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /^Confirm/ }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      `/surveys/${revisionId}/revision/`,
      expect.objectContaining({
        expected_revision: revisionId,
        questionnaire: expect.objectContaining({
          title: 'Revised event questionnaire',
        }),
      }),
      expect.anything(),
    ),
  );
});
it('confirms retained responses and exports before close', async () => {
  mount();
  fireEvent.click(screen.getByText('Close survey'));
  expect(post).not.toHaveBeenCalled();
  expect(
    screen.getByText(/Responses and queued exports are retained/),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /^Confirm/ }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      `/surveys/${revisionId}/close/`,
      {},
      expect.anything(),
    ),
  );
});
it('disabling future invitations uses PATCH and does not close or delete responses', async () => {
  mount();
  fireEvent.click(screen.getByText('Disable future invitations'));
  fireEvent.click(screen.getByRole('button', { name: /^Confirm/ }));
  await waitFor(() =>
    expect(patch).toHaveBeenCalledWith(
      `/surveys/${revisionId}/invitations/`,
      { enabled: false },
      expect.anything(),
    ),
  );
  expect(post).not.toHaveBeenCalled();
});
