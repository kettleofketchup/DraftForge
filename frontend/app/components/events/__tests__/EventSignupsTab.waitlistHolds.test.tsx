// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { EventSignupsTab } from '~/components/events/page/EventSignupsTab';
import { SignupActionsProvider } from '~/components/events/page/SignupActionsProvider';
import type { EventRosterOut } from '~/components/events/rosters.generated';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('~/features/conduct', () => ({ ConductBadge: () => null }));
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

const signupActions = new Proxy(
  {},
  {
    get: () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }),
  },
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
    status: 'waitlisted',
    placement: 'fill',
    fill_tier: 0,
    roster: 10,
    line_rank: id,
    waitlist_position: id,
    holds_seat: false,
    unmet_requirements: [],
    eligibility_reasons: [],
    ...overrides,
  } as unknown as EventSignupType;
}

const rosters = [
  { id: 10, name: 'Upper', order: 0 },
  { id: 20, name: 'Lower', order: 1 },
] as unknown as EventRosterOut[];

const event = {
  id: 1,
  organization: 1,
  auto_approve: true,
  staff_reason_policy: undefined,
} as unknown as EventType;

function renderTab(signups: EventSignupType[]) {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter>
          <SignupActionsProvider
            event={event}
            isAdmin
            signupActions={signupActions}
            signups={signups}
            currentUserId={1}
          >
            <EventSignupsTab
              surface="maybe"
              signups={signups}
              rosters={rosters}
              isAdmin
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

describe('EventSignupsTab waitlist holds', () => {
  const rows = [
    signup(1, {
      placement: 'awaiting_sort',
      fill_tier: null,
      roster: null,
      waitlist_position: null,
    }),
    signup(2, { roster: 20, fill_tier: 1 }),
    signup(3, {
      placement: 'out_of_range',
      fill_tier: null,
      roster: null,
      waitlist_position: null,
    }),
    signup(4),
    signup(5, { roster: 20 }),
  ];

  it('ranks fill rows per roster and badges held rows instead', () => {
    renderTab(rows);
    expect(screen.getByTestId('signup-rank-4')).toHaveTextContent('#1');
    expect(screen.getByTestId('signup-rank-5')).toHaveTextContent('#1');
    expect(screen.getByTestId('signup-rank-2')).toHaveTextContent('#2');
    expect(screen.getByTestId('signup-tier-2')).toHaveTextContent('Tier 1');
    expect(screen.queryByTestId('signup-rank-1')).toBeNull();
    expect(screen.getByTestId('signup-placement-hold-1')).toHaveTextContent(
      'Awaiting roster',
    );
    expect(screen.getByTestId('signup-placement-hold-3')).toHaveTextContent(
      'Outside skill range',
    );
    expect(
      screen.getAllByTestId('waitlist-group-heading').map((h) => h.textContent),
    ).toEqual(['Upper', 'Lower', 'Awaiting roster', 'Outside skill range']);
    const order = screen
      .getAllByTestId(/^event-signup-row-/)
      .map((el) => el.getAttribute('data-testid'));
    expect(order).toEqual([
      'event-signup-row-4',
      'event-signup-row-5',
      'event-signup-row-2',
      'event-signup-row-1',
      'event-signup-row-3',
    ]);
  });

  it('disables Approve on held rows and keeps it on fill rows', () => {
    renderTab(rows);
    expect(screen.getByTestId('approve-signup-1')).toBeDisabled();
    expect(screen.getByTestId('approve-signup-3')).toBeDisabled();
    expect(
      within(screen.getByTestId('approve-held-hint-1')).getByTestId(
        'approve-signup-1',
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId('approve-signup-4')).toBeEnabled();
    expect(screen.queryByTestId('approve-held-hint-4')).toBeNull();
  });
});
