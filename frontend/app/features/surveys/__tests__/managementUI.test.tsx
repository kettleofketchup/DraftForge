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
import { EventSurveySelection } from '../components/EventSurveySelection';
import { SurveyResponses } from '../components/SurveyResults';
import { SurveyTemplateEditor } from '../components/SurveyTemplateEditor';
import { invitation, revisionId } from './fixtures';
const { get, put, post } = vi.hoisted(() => ({
  get: vi.fn(),
  put: vi.fn(),
  post: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({ default: { get, put, post } }));
const access = { orgId: 7, viewerPk: 11, canRead: true, canManage: true };
const body = {
  questionnaire: invitation().questionnaire,
  audience: 'both' as const,
  timing: {
    delay_seconds: 3600,
    window_seconds: 86400,
    reminder_after_seconds: null,
  },
  enabled: true,
  default_selected: true,
  export_connection_id: null,
  expected_version: null,
};
const { expected_version: _expectedVersion, ...templateFields } = body;
const template = {
  ...templateFields,
  id: revisionId,
  version: 1,
  revision_id: revisionId,
  archived: false,
  edit_scope: 'future_instances',
};
let qc: QueryClient;
beforeEach(() => {
  vi.resetAllMocks();
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useUserStore.setState({
    currentUser: { pk: 11 } as UserType,
    currentUserStatus: 'resolved',
    hasHydrated: true,
  });
});
afterEach(() => {
  cleanup();
  qc.clear();
});
function mount(node: React.ReactNode) {
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>);
}
it('allows clearing frozen-cohort selection while the server says editable', async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: path.includes('templates')
        ? [template]
        : {
            event_id: 3,
            template_ids: [revisionId],
            selection_editable: true,
            selection_lock_reason: null,
            surveys: [],
          },
    }),
  );
  put.mockResolvedValue({
    data: {
      event_id: 3,
      template_ids: [],
      selection_editable: true,
      selection_lock_reason: null,
      surveys: [],
    },
  });
  mount(<EventSurveySelection eventId={3} access={access} />);
  await waitFor(() =>
    expect(screen.getByTestId('survey-selection-clear')).not.toBeDisabled(),
  );
  fireEvent.click(screen.getByTestId('survey-selection-clear'));
  fireEvent.click(screen.getByTestId('survey-selection-save'));
  await waitFor(() =>
    expect(put).toHaveBeenCalledWith(
      '/surveys/events/3/',
      { template_ids: [] },
      expect.anything(),
    ),
  );
});
it('loads event results for org staff without cancelling them through disabled admin hooks', async () => {
  get.mockResolvedValue({
    data: {
      event_id: 3,
      template_ids: [],
      selection_editable: true,
      selection_lock_reason: null,
      surveys: [],
    },
  });
  mount(
    <EventSurveySelection
      eventId={3}
      access={{ ...access, canManage: false }}
    />,
  );
  await screen.findByText('Event surveys');
  expect(screen.queryByTestId('survey-selection-save')).toBeNull();
  expect(get).toHaveBeenCalledTimes(1);
});
it('does not render controls or fetch for host-only access', () => {
  const view = mount(
    <EventSurveySelection
      eventId={3}
      access={{ ...access, canRead: false, canManage: false }}
    />,
  );
  expect(view.container.textContent).toBe('');
  expect(get).not.toHaveBeenCalled();
});
it('shows delivery-start lock and never claims a conflicting save succeeded', async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: path.includes('templates')
        ? [template]
        : {
            event_id: 3,
            template_ids: [revisionId],
            selection_editable: false,
            selection_lock_reason: 'delivery_started',
            surveys: [],
          },
    }),
  );
  mount(<EventSurveySelection eventId={3} access={access} />);
  await screen.findByText(/in-app publication or DM send-start/i);
  expect(screen.getByTestId('survey-selection-save')).toBeDisabled();
});
const earlierRevision = '90000000-0000-4000-8000-000000000009';
const response = {
  response_id: 'f57297c2-462a-4c55-9d6a-3dc015fd2b11',
  revision_id: revisionId,
  questionnaire: body.questionnaire,
  answers: {},
  event_name: 'Event',
  template_title: 'Feedback',
};
const summary = {
  response_count: 1,
  invitation_count: 2,
  completion_count: 1,
  invitation_states: { sent: 2 },
  reminder_states: {},
  export_states: { in_flight: 1 },
  revisions: [
    {
      revision_id: revisionId,
      questionnaire: body.questionnaire,
      response_count: 1,
      questions: [],
    },
    {
      revision_id: earlierRevision,
      questionnaire: body.questionnaire,
      response_count: 0,
      questions: [],
    },
  ],
};
const surveyInstance = {
  id: revisionId,
  template_id: revisionId,
  event_name: 'Event',
  template_title: 'Feedback',
  revision_id: revisionId,
  questionnaire: body.questionnaire,
  state: 'open',
  selection_active: true,
  future_invitations: true,
};
function mockResults() {
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: path.includes('/summary/')
        ? summary
        : path.includes('/results/')
          ? { responses: [response], next_cursor: null }
          : {
              event_id: 3,
              template_ids: [],
              selection_editable: false,
              selection_lock_reason: 'delivery_started',
              surveys: [surveyInstance],
            },
    }),
  );
}
it('separates results by revision and never renders respondent identities', async () => {
  mockResults();
  const view = mount(
    <SurveyResponses
      surveyId={revisionId}
      access={{ ...access, canManage: false }}
    />,
  );
  await screen.findByText(response.response_id);
  expect(view.container.querySelector('[data-sentry-block]')).not.toBeNull();
  expect(screen.queryByText(/close survey/i)).toBeNull();
  expect(screen.getByTestId('survey-result-revisions')).toBeInTheDocument();
  expect(screen.getByTestId('survey-responses-table')).toBeInTheDocument();
  expect(screen.queryByText('First page')).toBeNull();
});
it('opens a staff survey workspace from a compact event row', async () => {
  mockResults();
  mount(
    <EventSurveySelection
      eventId={3}
      access={{ ...access, canManage: false }}
    />,
  );
  expect(
    await screen.findByTestId(`survey-instance-counts-${revisionId}`),
  ).toHaveTextContent('1 of 2 completed · 1 response');
  expect(screen.queryByTestId('survey-results')).toBeNull();
  fireEvent.click(screen.getByTestId(`survey-open-${revisionId}`));
  const dialog = await screen.findByTestId('survey-workspace');
  expect(dialog).toHaveTextContent('Feedback');
  expect(await screen.findByTestId('survey-stat-rate')).toHaveTextContent(
    '50%',
  );
  expect(
    screen.getByTestId('survey-export_states-row-in_flight'),
  ).toHaveTextContent('In flight');
  expect(screen.queryByTestId('survey-workspace-tab-delivery')).toBeNull();
  expect(screen.queryByTestId('survey-workspace-tab-manage')).toBeNull();
  fireEvent.mouseDown(screen.getByTestId('survey-workspace-tab-responses'), {
    button: 0,
  });
  expect(await screen.findByText(response.response_id)).toBeInTheDocument();
});
it('edits exact future-template timing without nesting a form', () => {
  const onChange = vi.fn();
  const view = mount(
    <form>
      <SurveyTemplateEditor value={body} onChange={onChange} connections={[]} />
    </form>,
  );
  expect(view.container.querySelectorAll('form')).toHaveLength(1);
  fireEvent.change(screen.getByTestId('survey-delay'), {
    target: { value: '2' },
  });
  expect(onChange).toHaveBeenCalledWith(
    expect.objectContaining({
      timing: { ...body.timing, delay_seconds: 7200 },
    }),
  );
  expect(screen.getByText(/future event surveys only/i)).toBeInTheDocument();
});

it('shows a bound export connection the viewer cannot list', () => {
  render(
    <SurveyTemplateEditor
      value={{ ...body, export_connection_id: 42 }}
      onChange={vi.fn()}
      connections={[]}
    />,
  );
  expect(screen.getByTestId('survey-export-connection')).toHaveTextContent(
    'Connection #42',
  );
  expect(
    screen.getByText(/connection #42/i, { selector: 'p' }),
  ).toHaveTextContent('You need API access');
});
