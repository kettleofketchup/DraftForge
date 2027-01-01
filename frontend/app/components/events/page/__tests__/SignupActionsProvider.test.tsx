// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { EventSignupsTab } from '~/components/events/page/EventSignupsTab';
import { SignupActionsProvider } from '~/components/events/page/SignupActionsProvider';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('~/features/conduct', () => ({ ConductBadge: () => null }));
vi.mock('~/hooks/useResolvedUsers', () => ({
  useResolvedUsers: () => [],
}));
vi.mock('~/components/events/MmrApprovalModal', () => ({
  MmrApprovalModal: () => null,
}));

const signupActions = new Proxy(
  {},
  { get: () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }) },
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
    status: 'approved',
    placement: 'fill',
    holds_seat: true,
    unmet_requirements: [],
    eligibility_reasons: [],
    ...overrides,
  } as unknown as EventSignupType;
}

const event = {
  id: 1,
  organization: 1,
  auto_approve: true,
  staff_reason_policy: undefined,
} as unknown as EventType;

function renderPage(active: EventSignupType[], removed: EventSignupType[]) {
  const all = [...active, ...removed];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <SignupActionsProvider
            event={event}
            isAdmin
            signupActions={signupActions}
            signups={all}
            currentUserId={1}
            spotTransfer={{ event, signups: all }}
            onShowHistory={vi.fn()}
          >
            <EventSignupsTab
              surface="board"
              signups={active}
              isAdmin
              eventId={1}
              orgId={1}
              state="signups_open"
            />
            <EventSignupsTab
              surface="removed"
              signups={removed}
              isAdmin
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

describe('SignupActionsProvider', () => {
  it('renders descriptor ids inline and gates transfer per surface', () => {
    renderPage([signup(1)], [signup(2, { status: 'cancelled' })]);
    expect(screen.getByTestId('signup-confirm-1')).toBeInTheDocument();
    expect(screen.getByTestId('waitlist-signup-1')).toBeInTheDocument();
    expect(screen.getByTestId('signup-remove-1')).toBeInTheDocument();
    expect(
      screen.getByTestId('signup-history-btn-user-101'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('event-restore-btn')).toBeInTheDocument();
    expect(screen.getAllByTestId('signup-transfer-btn')).toHaveLength(1);
    expect(screen.queryByTestId('signup-remove-2')).toBeNull();
  });

  it('opens one shared remove dialog for the page', () => {
    renderPage([signup(1)], [signup(2, { status: 'cancelled' })]);
    fireEvent.click(screen.getByTestId('signup-remove-1'));
    expect(screen.getAllByRole('alertdialog')).toHaveLength(1);
    expect(screen.getByRole('alertdialog')).toHaveTextContent('Remove User');
  });
});
