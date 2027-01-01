// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { EventSignupsTab } from '~/components/events/page/EventSignupsTab';
import { SignupActionsProvider } from '~/components/events/page/SignupActionsProvider';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

vi.mock('~/features/conduct', () => ({
  ConductBadge: () => null,
}));
vi.mock('~/hooks/useResolvedUsers', () => ({
  useResolvedUsers: (pks: number[]) =>
    pks.map((pk) => ({ pk, username: `user_${pk}`, nickname: `Nick${pk}` })),
}));
vi.mock('~/components/events/MmrApprovalModal', () => ({
  MmrApprovalModal: () => null,
}));
vi.mock('~/components/user', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/user')>()),
  UserEventStrip: ({
    contextSlot,
    ...rest
  }: {
    contextSlot?: ReactNode;
    'data-testid'?: string;
  }) => <div data-testid={rest['data-testid']}>{contextSlot}</div>,
}));

const NOT_FOUND_TOOLTIP =
  'Steam has no account with this Friend ID. Ask the member to correct it before inviting.';
const UNCONFIRMED_TOOLTIP =
  "Steam couldn't be reached the last time this Friend ID was checked. Check it before inviting.";

function mutation() {
  return { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false };
}

const signupActions = new Proxy(
  {},
  { get: () => mutation() },
) as unknown as ReturnType<typeof useSignupActionMutations>;

function signup(
  id: number,
  overrides: Partial<EventSignupType> = {},
): EventSignupType {
  return {
    id,
    event: 1,
    user: id + 100,
    username: `user_${id + 100}`,
    user_avatar: null,
    user_data: null,
    dota_profile: null,
    status: 'approved',
    holds_seat: true,
    waitlist_position: null,
    org_user_mmr: null,
    unmet_requirements: [],
    ...overrides,
  } as unknown as EventSignupType;
}

const event = {
  id: 1,
  organization: 1,
  auto_approve: true,
  staff_reason_policy: undefined,
} as unknown as EventType;

function renderTab(signups: EventSignupType[], isAdmin = true) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter>
          <SignupActionsProvider
            event={event}
            isAdmin={isAdmin}
            signupActions={signupActions}
            signups={signups}
            currentUserId={1}
          >
            <EventSignupsTab
              surface="board"
              signups={signups}
              isAdmin={isAdmin}
              eventId={1}
              orgId={1}
              state="signups_open"
            />
          </SignupActionsProvider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  resetGameType();
});

describe('EventSignupsTab Friend ID marker', () => {
  it('shows the not-found badge with its tooltip in a destructive tone', () => {
    renderTab([signup(7, { friend_id_status: 'not_found' })]);
    const badge = screen.getByTestId('signup-friend-id-not-found-7');
    expect(badge).toHaveTextContent('Friend ID not found on Steam');
    expect(badge).toHaveAttribute('title', NOT_FOUND_TOOLTIP);
    expect(badge.className).toContain('text-destructive');
    expect(
      screen.queryByTestId('signup-friend-id-unconfirmed-7'),
    ).not.toBeInTheDocument();
  });

  it('shows the unconfirmed badge with its tooltip in a warning tone', () => {
    renderTab([signup(8, { friend_id_status: 'unconfirmed' })]);
    const badge = screen.getByTestId('signup-friend-id-unconfirmed-8');
    expect(badge).toHaveTextContent('Friend ID not confirmed');
    expect(badge).toHaveAttribute('title', UNCONFIRMED_TOOLTIP);
    expect(badge.className).toContain('text-warning');
    expect(
      screen.queryByTestId('signup-friend-id-not-found-8'),
    ).not.toBeInTheDocument();
  });

  it.each([null, undefined])('renders nothing for %s', (status) => {
    renderTab([signup(9, { friend_id_status: status })]);
    expect(screen.getByTestId('event-signup-status-9')).toBeInTheDocument();
    expect(
      screen.queryByTestId('signup-friend-id-not-found-9'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId('signup-friend-id-unconfirmed-9'),
    ).not.toBeInTheDocument();
  });

  it('hides the marker from non-admins', () => {
    renderTab(
      [
        signup(10, { friend_id_status: 'not_found' }),
        signup(11, { friend_id_status: 'unconfirmed' }),
      ],
      false,
    );
    expect(screen.getByTestId('event-signup-status-10')).toBeInTheDocument();
    expect(
      screen.queryByTestId('signup-friend-id-not-found-10'),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId('signup-friend-id-unconfirmed-11'),
    ).not.toBeInTheDocument();
  });

  it('shows the marker on approved signups, outside the hold-reason gate', () => {
    renderTab([
      signup(12, { status: 'approved', friend_id_status: 'unconfirmed' }),
      signup(13, { status: 'confirmed', friend_id_status: 'not_found' }),
    ]);
    expect(
      screen.queryByTestId('signup-hold-reason-12'),
    ).not.toBeInTheDocument();
    expect(
      screen.getByTestId('signup-friend-id-unconfirmed-12'),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId('signup-friend-id-not-found-13'),
    ).toBeInTheDocument();
  });
});
