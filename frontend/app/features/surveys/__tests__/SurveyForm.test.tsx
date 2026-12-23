// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { SurveyForm } from '../components/SurveyForm';
import {
  invitation,
  invitationId,
  optionId,
  questionIds,
  revisionId,
} from './fixtures';
const { get, put, post } = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: { get, put, post } }));
let qc: QueryClient;
function mount() {
  qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <SurveyForm viewerPk={11} invitationId={invitationId} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
async function ready() {
  await screen.findByLabelText('Highlight *');
}
async function review() {
  fireEvent.change(screen.getByLabelText('Highlight *'), {
    target: { value: 'Good matches' },
  });
  fireEvent.click(screen.getByTestId('survey-review'));
  await screen.findByTestId('survey-confirm');
}
beforeEach(() => {
  vi.resetAllMocks();
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'resolved',
    hasHydrated: true,
  });
  get.mockResolvedValue({ data: invitation() });
  put.mockResolvedValue({
    data: { revision_id: revisionId, answers: {}, version: 1 },
  });
  post.mockResolvedValue({ data: { status: 'submitted' } });
});
afterEach(() => {
  cleanup();
  qc?.clear();
});
describe('private response workflow', () => {
  it('renders five question types and saves an incomplete server draft without submitting', async () => {
    mount();
    await ready();
    expect(screen.getByLabelText('Comments').tagName).toBe('TEXTAREA');
    expect(screen.getByRole('radio', { name: 'Teams' })).toBeTruthy();
    expect(screen.getByRole('checkbox', { name: 'Draft' })).toBeTruthy();
    expect(screen.getByRole('radio', { name: '5' })).toBeTruthy();
    fireEvent.click(screen.getByTestId('survey-save'));
    await screen.findByText('Draft saved.');
    expect(post).not.toHaveBeenCalled();
    expect(put.mock.calls[0][1]).toEqual({
      revision_id: revisionId,
      answers: {},
    });
  });
  it('submits typed text, choice IDs, multiple choices and an integer rating after review', async () => {
    mount();
    await ready();
    fireEvent.change(screen.getByLabelText('Comments'), {
      target: { value: 'More events, please.' },
    });
    fireEvent.click(screen.getByRole('radio', { name: 'Teams' }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Draft' }));
    fireEvent.click(screen.getByRole('radio', { name: '5' }));
    await review();
    expect(screen.getByText('More events, please.')).toBeTruthy();
    expect(screen.getByText('Teams')).toBeTruthy();
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByText('Your response has been submitted.');
    expect(post.mock.calls[0][1].answers).toEqual({
      [questionIds[0]]: 'Good matches',
      [questionIds[1]]: 'More events, please.',
      [questionIds[2]]: optionId,
      [questionIds[3]]: [optionId],
      [questionIds[4]]: 5,
    });
  });
  it('requires valid answers and a separate explicit confirmation of the exact revision', async () => {
    mount();
    await ready();
    fireEvent.click(screen.getByTestId('survey-review'));
    await screen.findByText('This question is required.');
    expect(post).not.toHaveBeenCalled();
    await review();
    expect(screen.getByText('Good matches')).toBeTruthy();
    expect(
      screen.getByTestId('survey-review-panel').getAttribute('data-revision'),
    ).toBe(revisionId);
    expect(
      screen.getByText(
        'Your identity is not shown to organization staff, but what you write may identify you.',
      ),
    ).toBeTruthy();
    expect(screen.getByText(/Small audiences/)).toBeTruthy();
    expect(
      screen.getByText(
        /Answers are also sent to the configured external integration/,
      ),
    ).toBeTruthy();
    expect(post).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByText('Your response has been submitted.');
    expect(post.mock.calls[0][1]).toEqual({
      revision_id: revisionId,
      answers: { [questionIds[0]]: 'Good matches' },
      confirmed: true,
    });
    expect(screen.queryByTestId('survey-save')).toBeNull();
  });
  it('keeps original answers after a stale 409 and requires manually starting the new revision', async () => {
    mount();
    await ready();
    await review();
    const latest = invitation({
      revision_id: '20000000-0000-4000-8000-000000000002',
      questionnaire: {
        title: 'Updated',
        description: '',
        questions: [
          {
            id: questionIds[1],
            type: 'short_text',
            label: 'New question',
            description: '',
            required: true,
          },
        ],
      },
    });
    get.mockResolvedValue({ data: latest });
    post.mockRejectedValueOnce({
      isAxiosError: true,
      response: { status: 409, data: { code: 'survey_stale_revision' } },
    });
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByTestId('survey-stale');
    expect(screen.getByText('Good matches')).toBeTruthy();
    expect(screen.queryByTestId('survey-confirm')).toBeNull();
    fireEvent.click(screen.getByTestId('survey-use-current'));
    await screen.findByLabelText('New question *');
    expect(screen.getByText('Good matches')).toBeTruthy();
    expect(
      (screen.getByLabelText('New question *') as HTMLInputElement).value,
    ).toBe('');
    expect(post).toHaveBeenCalledTimes(1);
  });
  it('keeps earlier incompatible answers recoverable across repeated revision changes', async () => {
    mount();
    await ready();
    await review();
    const next = invitation({
      revision_id: '20000000-0000-4000-8000-000000000002',
    });
    get.mockResolvedValue({ data: next });
    post.mockRejectedValue({
      isAxiosError: true,
      response: { status: 409, data: { code: 'survey_stale_revision' } },
    });
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByTestId('survey-stale');
    fireEvent.click(screen.getByTestId('survey-use-current'));
    await ready();
    fireEvent.change(screen.getByLabelText('Highlight *'), {
      target: { value: 'Second version answer' },
    });
    fireEvent.click(screen.getByTestId('survey-review'));
    await screen.findByTestId('survey-confirm');
    get.mockResolvedValue({
      data: invitation({ revision_id: '20000000-0000-4000-8000-000000000003' }),
    });
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByTestId('survey-stale');
    fireEvent.click(screen.getByTestId('survey-use-current'));
    await ready();
    expect(screen.getByText('Good matches')).toBeTruthy();
    expect(screen.getByText('Second version answer')).toBeTruthy();
  });
  it('keeps original answers visible when the stale-version refresh fails', async () => {
    mount();
    await ready();
    await review();
    get.mockRejectedValue(new Error('Offline'));
    post.mockRejectedValueOnce({
      isAxiosError: true,
      response: { status: 409, data: { code: 'survey_stale_revision' } },
    });
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByTestId('survey-stale');
    await waitFor(() => expect(screen.getByText('Good matches')).toBeTruthy());
    expect(screen.queryByTestId('survey-confirm')).toBeNull();
  });
  it('preserves a stale saved draft for manual reconciliation, without remapping', async () => {
    get.mockResolvedValue({
      data: invitation({
        draft: {
          revision_id: '20000000-0000-4000-8000-000000000002',
          answers: { [questionIds[0]]: 'Old meaning' },
          version: 1,
        },
      }),
    });
    mount();
    await screen.findByTestId('survey-stale');
    expect(screen.getByText('Old meaning')).toBeTruthy();
    expect(
      screen.getByTestId('survey-stale').getAttribute('data-revision'),
    ).toBe('20000000-0000-4000-8000-000000000002');
    fireEvent.click(screen.getByTestId('survey-use-current'));
    await ready();
    expect(
      (screen.getByLabelText('Highlight *') as HTMLInputElement).value,
    ).toBe('');
    expect(screen.getByText('Old meaning')).toBeTruthy();
  });
  it('can retry a lost success receipt and shows an immutable receipt', async () => {
    post
      .mockRejectedValueOnce(new Error('Disconnected'))
      .mockResolvedValueOnce({ data: { status: 'already_submitted' } });
    mount();
    await ready();
    await review();
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByRole('alert');
    fireEvent.click(screen.getByTestId('survey-confirm'));
    await screen.findByText('Your response has been submitted.');
    expect(post).toHaveBeenCalledTimes(2);
  });
  it.each(['paused', 'closed', 'cancelled'])(
    'does not offer editing for %s instances',
    async (state) => {
      get.mockResolvedValue({
        data: invitation({ state, can_respond: false }),
      });
      mount();
      await screen.findByTestId('survey-unavailable');
      expect(screen.queryByTestId('survey-save')).toBeNull();
    },
  );
  it('renders an existing submitted receipt without draft answers', async () => {
    get.mockResolvedValue({
      data: invitation({ submitted: true, can_respond: false }),
    });
    mount();
    await screen.findByText('Your response has been submitted.');
    expect(screen.queryByLabelText('Highlight *')).toBeNull();
  });
  it('shows removed eligibility safely', async () => {
    get.mockRejectedValue({ isAxiosError: true, response: { status: 404 } });
    mount();
    await screen.findByRole('alert');
    expect(screen.queryByTestId('survey-save')).toBeNull();
  });
  it('unmounts private content immediately when the identity changes', async () => {
    mount();
    await ready();
    fireEvent.change(screen.getByLabelText('Highlight *'), {
      target: { value: 'Private answer' },
    });
    act(() => useUserStore.setState({ currentUser: { pk: 22 } as UserType }));
    await waitFor(() =>
      expect(screen.queryByLabelText('Highlight *')).toBeNull(),
    );
    expect(screen.queryByDisplayValue('Private answer')).toBeNull();
  });
});
