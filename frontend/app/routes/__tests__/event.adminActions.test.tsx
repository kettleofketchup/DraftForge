// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { MemoryRouter, Route, Routes, useParams } from 'react-router';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { baseEvent } from '~/components/events/__tests__/readyCheckModalFixtures';
import type { EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/index';
import { useUserStore } from '~/store/userStore';
import { resetGameType } from '~/test-utils/gameType';

const h = vi.hoisted(() => ({
  event: null as unknown,
  organization: null as unknown,
  completeEvent: vi.fn(),
  startRollCall: vi.fn(),
}));

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

vi.mock('~/hooks/useEvent', async (importOriginal) => {
  const mutation = (mutateAsync = vi.fn()) => ({
    mutate: vi.fn(),
    mutateAsync,
    isPending: false,
  });
  return {
    ...(await importOriginal<typeof import('~/hooks/useEvent')>()),
    useEvent: () => ({ data: h.event, isLoading: false, error: null }),
    useEventSignups: () => ({ data: [] }),
    useEventSignupUsers: () => undefined,
    useEventActionMutation: () => ({
      openSignups: mutation(),
      startRollCall: mutation(h.startRollCall),
      reopenSignups: mutation(),
      cancelEvent: mutation(),
      deleteEvent: mutation(),
      completeEvent: mutation(h.completeEvent),
    }),
    useSignupActionMutations: () => new Proxy({}, { get: () => mutation() }),
    useSignupMutation: () => mutation(),
  };
});

vi.mock('~/components/organization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/organization')>()),
  useOrganization: () => ({
    organization: h.organization,
    refetch: vi.fn(),
  }),
}));
vi.mock('~/features/org-features', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/features/org-features')>()),
  useOrgFeatureAccess: () => ({ settled: false }),
}));
vi.mock('~/features/conduct', () => ({
  ConductBadge: () => null,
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
vi.mock('~/features/rsvp-restrictions', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/features/rsvp-restrictions')>()),
  useRsvpRestrictionLookup: () => () => undefined,
}));
vi.mock('~/hooks/useMemberAccess', () => ({
  useMemberAccess: () => ({ canView: false, settled: false }),
}));
vi.mock('~/hooks/usePageNav', () => ({ usePageNav: () => undefined }));
vi.mock('~/hooks/useUserProfile', () => ({
  useUserDotaProfile: () => ({
    data: undefined,
    status: 'pending',
    refetch: vi.fn(),
  }),
}));

vi.mock('~/components/events/EventAdminActions', () => ({
  EventAdminActions: ({
    canEdit,
    onCompleteConfirmed,
    onStartRollCallClick,
  }: {
    canEdit: boolean;
    onCompleteConfirmed: () => void | Promise<void>;
    onStartRollCallClick: () => void;
  }) => (
    <>
      {canEdit && <button>edit</button>}
      <button onClick={() => void onCompleteConfirmed()}>complete</button>
      <button onClick={onStartRollCallClick}>start roll call</button>
    </>
  ),
}));
vi.mock('~/components/events/page/EventSignupsTab', () => ({
  EventSignupsTab: () => null,
}));
vi.mock('~/components/events/EditEventModal', () => ({
  EditEventModal: () => null,
}));
vi.mock('~/components/events/EventSignupModal', () => ({
  EventSignupModal: () => null,
}));
vi.mock('~/components/events/MySignupActions', () => ({
  MySignupActions: () => null,
}));

import EventPage from '../event';

const EVENT_ID = baseEvent.id;

function RollCall() {
  return <div data-testid="rollcall-page">{useParams().eventId}</div>;
}

function renderPage() {
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <MemoryRouter initialEntries={[`/events/${EVENT_ID}/signups`]}>
          <Routes>
            <Route path="events/:eventId/:tab?" element={<EventPage />} />
            <Route path="rollcall/:eventId" element={<RollCall />} />
          </Routes>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  h.event = {
    ...baseEvent,
    state: 'signups_open',
    user_can_manage: true,
  } satisfies EventType;
  h.organization = null;
  h.completeEvent.mockResolvedValue(h.event);
  h.startRollCall.mockResolvedValue(h.event);
  useUserStore.setState({
    currentUser: { pk: 1, username: 'viewer' } as UserType,
  } as never);
});

afterEach(() => {
  cleanup();
  resetGameType();
});

describe('EventPage admin action wiring', () => {
  it('completes the event once and confirms it', async () => {
    renderPage();
    fireEvent.click(screen.getByText('complete'));

    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith('Event completed'),
    );
    expect(h.completeEvent).toHaveBeenCalledTimes(1);
  });

  it('shows the API message when completing is refused', async () => {
    h.completeEvent.mockRejectedValue({
      response: { status: 400, data: { error: 'Event is not running' } },
    });
    renderPage();
    fireEvent.click(screen.getByText('complete'));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Event is not running'),
    );
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('confirms before starting roll call, then opens the roll call page', async () => {
    renderPage();
    fireEvent.click(screen.getByText('start roll call'));
    const confirm = await screen.findByTestId('event-rollcall-dialog-confirm');
    expect(h.startRollCall).not.toHaveBeenCalled();
    fireEvent.click(confirm);

    expect(await screen.findByTestId('rollcall-page')).toHaveTextContent(
      String(EVENT_ID),
    );
    expect(h.startRollCall).toHaveBeenCalledTimes(1);
    expect(toast.success).toHaveBeenCalledWith('Roll call started');
  });
});

describe('EventPage edit access', () => {
  const VIEWER = 1;
  const org = { pk: 1, owner_id: 9, admin_ids: [], staff_ids: [] };

  it.each([
    ['organization owner', { ...org, owner_id: VIEWER }],
    ['organization admin', { ...org, admin_ids: [VIEWER] }],
    ['organization staff', { ...org, staff_ids: [VIEWER] }],
  ])('offers Edit to the %s', (_role, organization) => {
    h.organization = organization;
    renderPage();
    expect(screen.getByText('edit')).toBeInTheDocument();
  });

  it('offers Edit to a site admin before the organization loads', () => {
    useUserStore.setState({
      currentUser: { pk: VIEWER, username: 'viewer', is_staff: true },
    } as never);
    renderPage();
    expect(screen.getByText('edit')).toBeInTheDocument();
  });

  it.each([
    ['league staff', org],
    ['a manager whose organization is still loading', null],
  ])('keeps the other admin actions but not Edit for %s', (_role, value) => {
    h.organization = value;
    renderPage();
    expect(screen.getByText('start roll call')).toBeInTheDocument();
    expect(screen.queryByText('edit')).toBeNull();
  });
});
