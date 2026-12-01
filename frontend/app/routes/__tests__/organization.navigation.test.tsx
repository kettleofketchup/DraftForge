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
import { createMemoryRouter, RouterProvider } from 'react-router';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { usePageNav } from '~/hooks/usePageNav';
import { usePageNavStore } from '~/store/pageNavStore';
import OrganizationDetailPage from '../organization';

const state = vi.hoisted(() => ({
  staff: true,
  member: true,
  leagues: [
    {
      pk: 81,
      name: 'Championship League',
      steam_league_id: 18980,
      tournament_count: 0,
    },
  ],
  usersEnabled: vi.fn(),
  refetch: vi.fn(),
  org: {
    pk: 80,
    name: 'Navigation Test Org',
    users_count: 8,
    members_viewer_pk: null,
  },
}));
vi.mock('~/root', () => ({ queryClient: {} }));
vi.mock('~/components/events/RepeatersList', () => ({
  RepeatersList: () => null,
}));
vi.mock('~/components/organization', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useOrganization: () => ({
    organization: state.org,
    isLoading: false,
    refetch: state.refetch,
  }),
  ClaimsTab: () => <div>Claims content</div>,
}));
vi.mock('~/components/league', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useLeagues: () => ({ leagues: state.leagues, isLoading: false }),
  CreateLeagueModal: () => null,
}));
vi.mock('~/components/events', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  CreateEventModal: () => null,
  EditRepeaterModal: () => null,
}));
vi.mock('~/hooks/useEvent', () => ({
  useEvents: () => ({ data: [], isLoading: false }),
  useEventRepeaters: () => ({ data: [], isLoading: false }),
  useEventRepeater: () => ({}),
  useEvent: () => ({}),
}));
vi.mock('~/hooks/useMemberAccess', () => ({
  useMemberAccess: () => ({ canView: state.member, settled: true }),
}));
vi.mock('~/hooks/useOrgUsers', () => ({
  useOrgUsers: (_: number, options: { enabled: boolean }) => {
    state.usersEnabled(options.enabled);
    return { users: [], pks: [], isLoading: false, isLoaded: true };
  },
}));
vi.mock('~/hooks/usePermissions', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useIsOrganizationOwner: () => false,
  useIsOrganizationAdmin: () => state.staff,
  useIsOrganizationStaff: () => state.staff,
}));
vi.mock('~/features/org-features', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  useOrgFeatureAccess: () => ({
    settled: true,
    standingTracks: [],
    canUsePromotion: false,
  }),
  LockedFeaturesPanel: () => null,
}));
vi.mock('~/features/mmr-requests', () => ({
  useMmrPendingCount: () => ({ data: { count: 2 } }),
  MmrRequestsTab: () => <div>MMR content</div>,
}));
vi.mock('~/features/claims', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  usePendingClaimsCount: () => 3,
}));
vi.mock('~/features/discord-connect', () => ({
  useDiscordBotStatus: () => ({}),
  useDiscordConnectResult: () => {},
}));
vi.mock('~/features/signup-records', () => ({
  ExportSignupRecordsButton: () => null,
}));
vi.mock(
  '~/components/organization/tabs/orgSettings/useOrgSettingsAccess',
  () => ({
    useOrgSettingsAccess: () => ({
      settled: true,
      canOpen: state.staff,
      visibleSectionIds: ['general'],
    }),
  }),
);
vi.mock('~/components/organization/OrgSettingsDialog', () => ({
  OrgSettingsDialog: () => <div data-testid="settings-dialog">Settings</div>,
}));
vi.mock('~/components/user/CSVImportModal', () => ({
  CSVImportModal: () => null,
}));
vi.mock('~/components/user/AddUserModal', () => ({ AddUserModal: () => null }));
vi.mock('~/components/user', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  UserList: () => (
    <input data-testid="member-local-edit" defaultValue="original" />
  ),
}));

let mobile = false;
let mediaListeners = new Set<() => void>();
function resize(isMobile: boolean) {
  act(() => {
    mobile = isMobile;
    mediaListeners.forEach((listener) => listener());
  });
}
beforeEach(() => {
  mobile = false;
  mediaListeners = new Set();
  state.staff = true;
  state.member = true;
  state.usersEnabled.mockClear();
  vi.stubGlobal('matchMedia', () => ({
    matches: mobile,
    addEventListener: (_: string, listener: () => void) =>
      mediaListeners.add(listener),
    removeEventListener: (_: string, listener: () => void) =>
      mediaListeners.delete(listener),
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  usePageNavStore.getState().clearPageNav();
});
function Predecessor() {
  usePageNav([{ value: 'old', label: 'Old page' }], 'old', () => {});
  return <div>Previous page</div>;
}
function setup(entries = ['/organizations/80?tab=events&sentinel=keep']) {
  const router = createMemoryRouter(
    [
      {
        path: '/organizations/:organizationId',
        Component: OrganizationDetailPage,
      },
      { path: '/previous', Component: Predecessor },
    ],
    { initialEntries: entries },
  );
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, view };
}
it('sizes league columns from the content container rather than the viewport', () => {
  setup(['/organizations/80']);
  const grid = screen.getByRole('link', {
    name: /Championship League/,
  }).parentElement!;
  expect(grid.classList.contains('@2xl:grid-cols-2')).toBe(true);
  expect(grid.classList.contains('md:grid-cols-2')).toBe(false);
  expect(
    grid.parentElement?.parentElement?.classList.contains('@container'),
  ).toBe(true);
});
it('integrates searchable vertical navigation with replace URL semantics and independent settings', async () => {
  const { router } = setup();
  expect(
    screen
      .getByRole('tablist', { name: 'Organization sections' })
      .getAttribute('aria-orientation'),
  ).toBe('vertical');
  expect(
    screen.getByRole('tabpanel', { name: 'Events' }).getAttribute('aria-label'),
  ).toBe('Events');
  const input = screen.getByTestId('org-section-search-desktop');
  fireEvent.change(input, { target: { value: 'members' } });
  expect(
    state.usersEnabled.mock.calls.every(([enabled]) => enabled === false),
  ).toBe(true);
  fireEvent.keyDown(input, { key: 'Enter' });
  await waitFor(() =>
    expect(router.state.location.search).toBe('?tab=users&sentinel=keep'),
  );
  expect(router.state.historyAction).toBe('REPLACE');
  expect(screen.getByRole('tabpanel').getAttribute('aria-label')).toBe('Users');
  fireEvent.click(screen.getByTestId('org-settings-button'));
  await waitFor(() =>
    expect(
      new URLSearchParams(router.state.location.search).has('settings'),
    ).toBe(true),
  );
  expect(new URLSearchParams(router.state.location.search).get('tab')).toBe(
    'users',
  );
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.mouseDown(screen.getByTestId('org-tab-leagues'), {
    button: 0,
    ctrlKey: false,
  });
  await waitFor(() =>
    expect(new URLSearchParams(router.state.location.search).has('tab')).toBe(
      false,
    ),
  );
  expect(
    new URLSearchParams(router.state.location.search).get('sentinel'),
  ).toBe('keep');
  expect(
    new URLSearchParams(router.state.location.search).has('settings'),
  ).toBe(true);
});
it('cleans predecessor global registration without installing another one', async () => {
  const { router } = setup(['/previous']);
  expect(usePageNavStore.getState().options?.[0].value).toBe('old');
  await act(async () => {
    await router.navigate('/organizations/80');
  });
  expect(usePageNavStore.getState().options).toBeNull();
});
it('updates navigation through external history and removes revoked search results', async () => {
  const { router } = setup([
    '/organizations/80?tab=events',
    '/organizations/80?tab=users',
  ]);
  await act(async () => {
    await router.navigate(-1);
  });
  expect(
    screen.getByTestId('org-tab-events').getAttribute('aria-selected'),
  ).toBe('true');
  const search = screen.getByTestId('org-section-search-desktop');
  fireEvent.change(search, { target: { value: 'review' } });
  expect(screen.getByTestId('org-tab-claims')).toBeTruthy();
  state.staff = false;
  await act(async () => {
    await router.navigate('/organizations/80?tab=events&sentinel=changed');
  });
  expect(screen.queryByTestId('org-tab-claims')).toBeNull();
  expect(screen.queryByTestId('org-tab-mmr-requests')).toBeNull();
  expect(screen.getByRole('status').textContent).toContain('No sections match');
});
it('preserves actual route panel identity and local edits across md transitions', () => {
  setup(['/organizations/80?tab=users']);
  const field = screen.getByTestId('member-local-edit');
  fireEvent.change(field, { target: { value: 'local unsaved value' } });
  resize(true);
  expect(screen.getByTestId('org-section-launcher').textContent).toContain(
    'Users',
  );
  expect(screen.getByTestId('member-local-edit')).toBe(field);
  resize(false);
  expect(screen.getByTestId('member-local-edit')).toBe(field);
  expect((field as HTMLInputElement).value).toBe('local unsaved value');
});
it('follows external history in the phone launcher and recovers unsupported links', async () => {
  mobile = true;
  const { router } = setup([
    '/organizations/80?tab=events',
    '/organizations/80?tab=users',
  ]);
  const launcher = screen.getByTestId('org-section-launcher');
  expect(launcher.textContent).toContain('Users');
  await act(async () => {
    await router.navigate(-1);
  });
  expect(launcher.textContent).toContain('Events');
  await act(async () => {
    await router.navigate('/organizations/80?tab=unrecognized');
  });
  expect(launcher.textContent).toContain('Choose section');
  expect(launcher.textContent).not.toContain('unrecognized');
});
