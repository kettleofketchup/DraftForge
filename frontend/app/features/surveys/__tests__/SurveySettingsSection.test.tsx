// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from '@testing-library/react';
import type { ReactNode, RefObject } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { OrganizationType } from '~/components/organization/schemas';
import { useOrgSettingsAccess } from '~/components/organization/tabs/orgSettings/useOrgSettingsAccess';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import type { SettingsFormUnit } from '~/components/patterns/settingsSaveBar';
import type { UserType } from '~/components/user/types';
import { useUserStore } from '~/store/userStore';
import { useSurveySettingsSection } from '../components/SurveySettingsSection';
const { get, post, remove } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  remove: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({
  default: { get, post, delete: remove },
}));
const org = {
  pk: 7,
  owner_id: 11,
  members_viewer_pk: 11,
  features: [],
} as unknown as OrganizationType;
vi.mock('~/components/organization/hooks/useOrganization', () => ({
  useOrganization: () => ({ organization: org }),
}));
let qc: QueryClient;
let unit: SettingsFormUnit;
const selectSection = vi.fn();
const sectionsRef = {
  current: { selectSection },
} as unknown as RefObject<SettingsDialogHandle<string> | null>;
function Harness({ enabled = true }: { enabled?: boolean }) {
  const section = useSurveySettingsSection(7, enabled, sectionsRef);
  unit = section.unit;
  return <form>{section.content}</form>;
}
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={qc}>{children}</QueryClientProvider>
);
beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue({ data: [] });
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
it('registers admin surveys and feature-independent connection settings', () => {
  const { result } = renderHook(() => useOrgSettingsAccess(org), { wrapper });
  expect(result.current.visibleSectionIds).toContain('surveys');
  expect(result.current.visibleSectionIds).toContain('api-access');
});
it('disabled section makes no requests and can toggle hook visibility safely', async () => {
  const view = render(<Harness enabled={false} />, { wrapper });
  expect(get).not.toHaveBeenCalled();
  view.rerender(<Harness enabled />);
  await screen.findByTestId('survey-template-create');
  view.rerender(<Harness enabled={false} />);
  expect(screen.queryByTestId('survey-template-create')).toBeNull();
});
it('dirty/discard/save participate in the host unit with no nested form', async () => {
  const view = render(<Harness />, { wrapper });
  await waitFor(() =>
    expect(screen.getByTestId('survey-template-create')).not.toBeDisabled(),
  );
  fireEvent.click(screen.getByTestId('survey-template-create'));
  expect(unit.isDirty).toBe(true);
  expect(view.container.querySelectorAll('form')).toHaveLength(1);
  let ok = true;
  await act(async () => {
    ok = await unit.save();
  });
  expect(ok).toBe(false);
  expect(post).not.toHaveBeenCalled();
  expect(selectSection).toHaveBeenCalledWith('surveys');
  expect(screen.getByRole('alert')).toHaveFocus();
  act(() => unit.discard());
  expect(unit.isDirty).toBe(false);
});
it('saves multiple independent templates with explicit timing, enabled and default flags', async () => {
  let serial = 0;
  post.mockImplementation((_path, payload) => {
    const { expected_version: _expected, ...fields } = payload;
    serial += 1;
    return Promise.resolve({
      data: {
        ...fields,
        id: `60000000-0000-4000-8000-00000000000${serial}`,
        revision_id: `70000000-0000-4000-8000-00000000000${serial}`,
        version: 1,
        archived: false,
        edit_scope: 'future_instances',
      },
    });
  });
  render(<Harness />, { wrapper });
  await waitFor(() =>
    expect(screen.getByTestId('survey-template-create')).not.toBeDisabled(),
  );
  for (const title of ['Attendee feedback', 'Staff debrief']) {
    fireEvent.click(screen.getByTestId('survey-template-create'));
    fireEvent.change(screen.getByTestId('survey-template-title'), {
      target: { value: title },
    });
    fireEvent.change(screen.getByTestId('survey-editor-question-0'), {
      target: { value: 'What should improve?' },
    });
    fireEvent.change(screen.getByTestId('survey-delay'), {
      target: { value: '3600' },
    });
    fireEvent.click(screen.getByTestId('survey-template-enabled'));
    fireEvent.click(screen.getByTestId('survey-template-default'));
  }
  let saved = false;
  await act(async () => {
    saved = await unit.save();
  });
  expect(saved).toBe(true);
  expect(post).toHaveBeenCalledTimes(2);
  expect(unit.isDirty).toBe(false);
  expect(
    post.mock.calls.map(([, payload]) => payload.questionnaire.title),
  ).toEqual(['Attendee feedback', 'Staff debrief']);
  expect(post.mock.calls[0][1]).toMatchObject({
    enabled: true,
    default_selected: true,
    timing: {
      delay_seconds: 3600,
      window_seconds: 604800,
      reminder_after_seconds: null,
    },
    expected_version: null,
  });
});
it('archives only the selected template after retained-data confirmation and version check', async () => {
  const template = {
    id: '60000000-0000-4000-8000-000000000001',
    revision_id: '70000000-0000-4000-8000-000000000001',
    version: 4,
    questionnaire: {
      title: 'Archive target',
      description: '',
      questions: [
        {
          id: '80000000-0000-4000-8000-000000000001',
          type: 'long_text',
          label: 'Feedback?',
          description: '',
          required: false,
        },
      ],
    },
    audience: 'staff',
    timing: {
      delay_seconds: 0,
      window_seconds: 86400,
      reminder_after_seconds: null,
    },
    enabled: true,
    default_selected: true,
    archived: false,
    export_connection_id: null,
    edit_scope: 'future_instances',
  };
  get.mockImplementation((path: string) =>
    Promise.resolve({ data: path.includes('/templates/') ? [template] : [] }),
  );
  remove.mockResolvedValue({
    data: {
      ...template,
      version: 5,
      archived: true,
      enabled: false,
      default_selected: false,
    },
  });
  render(<Harness />, { wrapper });
  fireEvent.click(await screen.findByText('Archive target'));
  fireEvent.click(screen.getByTestId('survey-template-archive'));
  expect(remove).not.toHaveBeenCalled();
  expect(
    screen.getByText(/Existing responses and queued exports are retained/),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByTestId('survey-template-confirm-archive'));
  await waitFor(() =>
    expect(remove).toHaveBeenCalledWith(
      `/surveys/organizations/7/templates/${template.id}/`,
      { sensitiveData: true, data: { expected_version: 4 } },
    ),
  );
});
