// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SignupAdmissionError } from '~/components/api/eventsAPI';
import { baseEvent } from '~/components/events/__tests__/readyCheckModalFixtures';
import type { EventSignupType } from '~/components/events/schemas';
import { eligibilityReasonSchema } from '~/components/events/schemas';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/index';
import { useUserStore } from '~/store/userStore';

import { rosterViewFor } from './rosterViewHarness';

const h = vi.hoisted(() => ({
  manage: false,
  allowTransfer: true,
  allowUserSignups: true,
  state: 'signups_open',
  transferSpot: vi.fn(),
  signup: vi.fn(),
  toastSuccess: vi.fn(),
  toastError: vi.fn(),
  getRosterView: vi.fn(),
}));
vi.mock('~/components/api/eventsAPI', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/eventsAPI')>()),
  getRosterView: h.getRosterView,
}));
vi.mock('sonner', () => ({
  toast: { error: h.toastError, success: h.toastSuccess },
}));
vi.mock('~/components/api/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/api')>()),
  getEventEligibility: vi.fn().mockResolvedValue({
    admissible: true,
    reasons: [],
    has_registered_steam_id: true,
  }),
  transferSpot: h.transferSpot,
}));
vi.mock('~/hooks/useEvent', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/hooks/useEvent')>()),
  useEvent: () => ({
    data: {
      ...baseEvent,
      state: h.state,
      allow_spot_transfer: h.allowTransfer,
      allow_user_signups: h.allowUserSignups,
      user_can_manage: h.manage,
      staff_reason_policy: 'optional',
    },
    isLoading: false,
    error: null,
  }),
  useEventSignups: () => ({
    data: [
      {
        id: 101,
        event: baseEvent.id,
        user: 21,
        username: 'player',
        user_avatar: null,
        user_data: null,
        dota_profile: null,
        status: 'approved',
        holds_seat: true,
        line_rank: 3,
        org_user_mmr: null,
      } as EventSignupType,
    ],
  }),
  useEventSignupUsers: () => undefined,
  useEventActionMutation: () =>
    new Proxy(
      {},
      {
        get: () => ({
          mutate: vi.fn(),
          mutateAsync: vi.fn(),
          isPending: false,
        }),
      },
    ),
  useSignupMutation: () => ({
    mutate: vi.fn(),
    mutateAsync: h.signup,
    isPending: false,
  }),
}));
vi.mock('~/hooks/useUserSearch', () => ({
  useUserSearch: (query: string) => ({
    term: query,
    results: [
      {
        pk: 31,
        username: 'Sam',
        nickname: null,
        avatarUrl: null,
        membership: 'org',
      },
    ],
    status: 'done',
    error: null,
  }),
}));
vi.mock('~/components/organization', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/organization')>()),
  useOrganization: () => ({ organization: null, refetch: vi.fn() }),
}));
vi.mock('~/features/org-features', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/features/org-features')>()),
  useOrgFeatureAccess: () => ({ settled: false }),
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
  useMemberAccess: () => ({ canView: false, settled: false }),
}));
vi.mock('~/hooks/usePageNav', () => ({ usePageNav: () => undefined }));
vi.mock('~/hooks/useResolvedUsers', () => ({
  useResolvedUsers: (pks: number[]) =>
    pks.map((pk) => ({ pk, username: `user_${pk}` })),
}));
vi.mock('~/hooks/useUserProfile', () => ({
  useUserDotaProfile: () => ({
    data: undefined,
    status: 'success',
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
  EventSignupModal: ({ open }: { open: boolean }) =>
    open ? <div data-testid="event-signup-modal-open" /> : null,
}));
vi.mock('~/components/events/EventSignupModal/evaluateSignupGap', () => ({
  evaluateSignupGap: () => 'complete',
}));
vi.mock('~/components/lobby/EventLobbyPassword', () => ({
  EventLobbyPassword: () => null,
}));
vi.mock('~/components/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/user')>()),
  UserEventStrip: ({
    actionSlot,
    ...rest
  }: {
    actionSlot?: ReactNode;
    'data-testid'?: string;
  }) => <div data-testid={rest['data-testid']}>{actionSlot}</div>,
}));

import EventPage from '../event';

function renderPage(viewerPk: number) {
  useUserStore.setState({
    currentUser: { pk: viewerPk, username: 'viewer' } as UserType,
  } as never);
  render(
    <QueryClientProvider
      client={
        new QueryClient({
          defaultOptions: {
            queries: { retry: false },
            mutations: { retry: false },
          },
        })
      }
    >
      <TooltipProvider>
        <SharedPopoverProvider>
          <MemoryRouter initialEntries={[`/events/${baseEvent.id}/roster`]}>
            <Routes>
              <Route path="events/:eventId/:tab?" element={<EventPage />} />
            </Routes>
          </MemoryRouter>
        </SharedPopoverProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

const reason = eligibilityReasonSchema.parse({
  code: 'conduct_below_threshold',
  severity: 'block',
  rule: 'conduct-threshold',
  message: 'Your attendance record is below what this event requires.',
  fixes: [{ kind: 'contact_host', label: 'Ask an event host', url: '/user/3' }],
});

beforeEach(() => {
  vi.clearAllMocks();
  h.getRosterView.mockResolvedValue(
    rosterViewFor([
      { id: 101, user: 21, status: 'approved', holds_seat: true },
    ]),
  );
  h.manage = false;
  h.allowTransfer = true;
  h.allowUserSignups = true;
  h.state = 'signups_open';
});
afterEach(cleanup);

describe('event page direct signup feedback', () => {
  it('opens the shared feedback dialog for a refusal, not a toast', async () => {
    h.signup.mockRejectedValueOnce(
      new SignupAdmissionError({ error: 'No', reasons: [reason] }, 400),
    );
    renderPage(99);
    fireEvent.click(screen.getByTestId('event-signup-btn'));
    const dialog = await screen.findByTestId('signup-feedback-dialog');
    expect(dialog).toHaveAttribute('data-mode', 'refused');
    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      "We couldn't sign you up",
    );
    expect(dialog).toHaveTextContent(reason.message);
    expect(
      within(dialog).getByRole('link', { name: 'Ask an event host' }),
    ).toHaveAttribute('href', '/user/3');
    expect(h.toastError).not.toHaveBeenCalled();
    expect(screen.queryByTestId('event-signup-modal-open')).toBeNull();
    fireEvent.click(within(dialog).getByTestId('signup-feedback-done'));
    await waitFor(() =>
      expect(screen.queryByTestId('signup-feedback-dialog')).toBeNull(),
    );
  });

  it('explains a pending RSVP with its reasons', async () => {
    h.signup.mockResolvedValueOnce({
      id: 7,
      status: 'pending_approval',
      eligibility_reasons: [reason],
    });
    renderPage(99);
    fireEvent.click(screen.getByTestId('event-signup-btn'));
    const dialog = await screen.findByTestId('signup-feedback-dialog');
    expect(dialog).toHaveAttribute('data-mode', 'pending');
    expect(dialog).toHaveTextContent('Your RSVP is pending staff approval');
    expect(h.toastSuccess).not.toHaveBeenCalled();
  });

  it('keeps the toast for an ordinary signup and a Maybe', async () => {
    h.signup.mockResolvedValueOnce({ id: 7, status: 'approved' });
    renderPage(99);
    fireEvent.click(screen.getByTestId('event-signup-btn'));
    await waitFor(() =>
      expect(h.toastSuccess).toHaveBeenCalledWith('Signed up!'),
    );
    h.signup.mockResolvedValueOnce({ id: 7, status: 'tentative' });
    fireEvent.click(screen.getByTestId('event-tentative-btn'));
    await waitFor(() =>
      expect(h.toastSuccess).toHaveBeenCalledWith('Signed up as a Maybe'),
    );
    expect(screen.queryByTestId('signup-feedback-dialog')).toBeNull();
  });
});
