// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import {
  MemoryRouter,
  Route,
  Routes,
  useLocation,
  useNavigationType,
} from 'react-router';
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';

import { baseEvent } from '~/components/events/__tests__/readyCheckModalFixtures';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/index';
import { useUserStore } from '~/store/userStore';
import { resetGameType } from '~/test-utils/gameType';

import { rosterViewFor } from './rosterViewHarness';

const h = vi.hoisted(() => ({
  event: null as unknown,
  signups: [] as unknown[],
  onStale: null as null | (() => void),
  pageNav: null as null | { value: string }[],
  pageNavActive: null as null | string,
  location: null as null | { pathname: string; type: string },
  getEventSignupHistory: vi.fn(),
  adminAddSignup: vi.fn(),
  getRosterView: vi.fn(),
}));

vi.mock('~/components/api/eventsAPI', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/eventsAPI')>()),
  getRosterView: h.getRosterView,
}));

vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getEventEligibility: vi.fn().mockResolvedValue({
    admissible: true,
    reasons: [],
    has_registered_steam_id: true,
  }),
  getEventSignupHistory: h.getEventSignupHistory,
  adminAddSignup: h.adminAddSignup,
}));

vi.mock('~/hooks/useEvent', async (importOriginal) => {
  const actual = await importOriginal<typeof import('~/hooks/useEvent')>();
  const mutation = () => ({
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
    isPending: false,
  });
  const signupActions = {
    approve: mutation(),
    reject: mutation(),
    demote: mutation(),
    confirm: mutation(),
    unconfirm: mutation(),
    reinstate: mutation(),
    voidWithdrawal: mutation(),
    recheck: mutation(),
    transfer: mutation(),
    cancel: mutation(),
  };
  return {
    ...actual,
    useEvent: () => ({ data: h.event, isLoading: false, error: null }),
    useEventSignups: () => ({ data: h.signups }),
    useEventSignupUsers: () => undefined,
    useEventActionMutation: () => new Proxy({}, { get: () => mutation() }),
    useSignupActionMutations: (eventId: number) => ({
      ...signupActions,
      adminAdd: actual.useSignupActionMutations(eventId).adminAdd,
    }),
    useSignupMutation: () => mutation(),
  };
});

vi.mock('~/components/organization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/organization')>()),
  useOrganization: () => ({ organization: null, refetch: vi.fn() }),
}));

vi.mock('~/features/org-features', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/features/org-features')>()),
  useOrgFeatureAccess: () => ({ settled: false }),
  removeFeatureQueries: vi.fn(),
  invalidateConductQueries: vi.fn(async () => undefined),
}));

vi.mock('~/features/conduct', () => ({
  ConductBadge: () => null,
  conductBadgeLabels: () => [],
  EventConductSection: () => null,
  useEventConduct: () => ({ memberFor: undefined }),
}));
vi.mock('~/features/leadership', () => ({
  EventLeadershipBanner: () => null,
  EventLeadershipSection: () => null,
}));
vi.mock('~/features/promotion', () => ({
  canPromoteEvent: () => false,
  PromoteEventButton: () => null,
}));

vi.mock('~/hooks/useMemberAccess', () => ({
  useMemberAccess: (_source: unknown, onStale: () => void) => {
    h.onStale = onStale;
    return { canView: false, settled: false };
  },
}));
vi.mock('~/hooks/usePageNav', () => ({
  usePageNav: (options: { value: string }[] | null, active: string) => {
    h.pageNav = options;
    h.pageNavActive = active;
  },
}));
vi.mock('~/hooks/useResolvedUsers', () => ({
  useResolvedUsers: (pks: number[]) =>
    pks.map((pk) => ({ pk, username: `user_${pk}`, nickname: `Nick${pk}` })),
}));
vi.mock('~/hooks/useUserProfile', () => ({
  useUserDotaProfile: () => ({
    data: undefined,
    status: 'pending',
    refetch: vi.fn(),
  }),
}));

vi.mock('~/components/events/EventAdminActions', () => ({
  EventAdminActions: () => null,
}));
vi.mock('~/components/events/OpsNoticesCard', () => ({
  OpsNoticesCard: () => null,
}));
vi.mock('~/components/events/EventStaffCard', () => ({
  EventStaffSection: () => null,
}));
vi.mock('~/components/events/SubscriberList', () => ({
  SubscriberList: () => null,
}));
vi.mock('~/components/events/DiscordLogSection', () => ({
  DiscordLogSection: () => null,
}));
vi.mock('~/components/events/EditEventModal', () => ({
  EditEventModal: () => null,
}));
vi.mock('~/components/events/EventSignupModal', () => ({
  EventSignupModal: () => null,
}));
vi.mock('~/components/events/MmrApprovalModal', () => ({
  MmrApprovalModal: () => null,
}));
vi.mock('~/components/events/MySignupActions', () => ({
  MySignupActions: () => null,
}));
vi.mock('~/components/lobby/EventLobbyPassword', () => ({
  EventLobbyPassword: () => null,
}));
vi.mock('~/components/user/AddUserModal', () => ({
  AddUserModal: ({
    onAdd,
  }: {
    onAdd: (p: { user_id: number }) => Promise<unknown>;
  }) => (
    <button
      data-testid="mock-add-user"
      onClick={() => void onAdd({ user_id: 5 })}
    >
      add
    </button>
  ),
}));
vi.mock('~/components/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/user')>()),
  UserEventStrip: ({
    contextSlot,
    actionSlot,
    ...rest
  }: {
    contextSlot?: ReactNode;
    actionSlot?: ReactNode;
    'data-testid'?: string;
  }) => (
    <div data-testid={rest['data-testid']}>
      {contextSlot}
      {actionSlot}
    </div>
  ),
}));

import EventPage from '../event';

function LocationProbe() {
  const location = useLocation();
  h.location = { pathname: location.pathname, type: useNavigationType() };
  return null;
}

beforeAll(() => {
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.releasePointerCapture ??= () => undefined;
  Element.prototype.scrollIntoView ??= () => undefined;
});

const EVENT_ID = baseEvent.id;

function makeEvent(overrides: Partial<EventType> = {}): EventType {
  return {
    ...baseEvent,
    state: 'signups_open',
    user_can_manage: true,
    ...overrides,
  };
}

function signup(id: number, user: number): EventSignupType {
  return {
    id,
    event: EVENT_ID,
    user,
    username: `user_${user}`,
    user_avatar: null,
    user_data: null,
    dota_profile: null,
    status: 'approved',
    holds_seat: true,
    waitlist_position: null,
    org_user_mmr: null,
  } as unknown as EventSignupType;
}

function renderPage(tab = 'roster') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <SharedPopoverProvider>
          <MemoryRouter initialEntries={[`/events/${EVENT_ID}/${tab}`]}>
            <Routes>
              <Route
                path="events/:eventId/:tab?"
                element={
                  <>
                    <EventPage />
                    <LocationProbe />
                  </>
                }
              />
            </Routes>
          </MemoryRouter>
        </SharedPopoverProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return client;
}

beforeEach(() => {
  vi.clearAllMocks();
  h.event = makeEvent();
  h.signups = [signup(101, 21), signup(102, 22)];
  h.onStale = null;
  h.pageNav = null;
  h.pageNavActive = null;
  h.location = null;
  h.getEventSignupHistory.mockResolvedValue({
    count: 0,
    next: null,
    previous: null,
    results: [],
  });
  h.adminAddSignup.mockResolvedValue({ user_data: null });
  h.getRosterView.mockImplementation(async () =>
    rosterViewFor(h.signups as EventSignupType[]),
  );
  useUserStore.setState({
    currentUser: { pk: 1, username: 'viewer' } as UserType,
  } as never);
});

afterEach(() => {
  cleanup();
  resetGameType();
});

describe('EventPage Roster tab', () => {
  it.each(['signups', 'waitlist'])(
    'replaces the old %s link with the roster tab for a member',
    async (tab) => {
      h.event = makeEvent({ user_can_manage: false });
      renderPage(tab);

      expect(await screen.findByTestId('roster-board')).toBeTruthy();
      expect(screen.getByTestId('event-tab-roster')).toHaveAttribute(
        'data-state',
        'active',
      );
      await waitFor(() =>
        expect(h.location).toEqual({
          pathname: `/events/${EVENT_ID}/roster`,
          type: 'REPLACE',
        }),
      );
      expect(h.pageNavActive).toBe('roster');
      expect(screen.queryByTestId('event-tab-signups')).toBeNull();
      expect(screen.queryByTestId('event-tab-waitlist')).toBeNull();
    },
  );

  it('counts the board in the Roster trigger once it loads', async () => {
    h.signups = [
      signup(101, 21),
      {
        ...signup(103, 23),
        status: 'waitlisted',
        holds_seat: false,
        placement: 'out_of_range',
      } as unknown as EventSignupType,
    ];
    renderPage();
    await screen.findByTestId('roster-board');
    expect(screen.getByTestId('event-tab-roster')).toHaveTextContent(
      'Roster (2)',
    );
    expect(h.pageNav).toContainEqual({ value: 'roster', label: '2 Roster' });
  });

  it('keeps the Removed tab working when the board fails to load', async () => {
    h.getRosterView.mockRejectedValue(new Error('boom'));
    h.signups = [
      signup(101, 21),
      {
        ...signup(104, 24),
        status: 'waitlisted',
        holds_seat: false,
      } as unknown as EventSignupType,
      {
        ...signup(105, 25),
        status: 'cancelled',
        holds_seat: false,
      } as unknown as EventSignupType,
    ];
    renderPage();

    expect(await screen.findByTestId('roster-board-error')).toBeTruthy();
    expect(screen.getByTestId('event-tab-roster')).toHaveTextContent(
      'Roster (2)',
    );
    const removed = screen.getByTestId('event-tab-removed');
    fireEvent.mouseDown(removed, { button: 0, ctrlKey: false });
    await waitFor(() =>
      expect(removed).toHaveAttribute('data-state', 'active'),
    );
    expect(screen.getByTestId('event-signup-row-105')).toBeTruthy();
  });

  it.each([
    ['separate', true],
    ['fill_list', false],
  ] as const)(
    'shows the desktop Maybe trigger under %s: %s',
    async (placement, shown) => {
      h.event = makeEvent({ maybe_placement: placement });
      h.signups = [
        {
          ...signup(106, 26),
          status: 'tentative',
          holds_seat: false,
        } as unknown as EventSignupType,
      ];
      renderPage();
      await screen.findByTestId('roster-board');
      expect(screen.queryByTestId('event-tab-tentative') !== null).toBe(shown);
      expect(h.pageNav?.some((o) => o.value === 'tentative')).toBe(shown);
    },
  );

  it('sends a fill_list event on the Maybe tab to the roster', async () => {
    h.event = makeEvent({ maybe_placement: 'fill_list' });
    renderPage('tentative');
    expect(await screen.findByTestId('roster-board')).toBeTruthy();
    expect(screen.getByTestId('event-tab-roster')).toHaveAttribute(
      'data-state',
      'active',
    );
  });
});
