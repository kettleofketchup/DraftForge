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
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { EventSignupsTab } from '~/components/events/page/EventSignupsTab';
import { SignupActionsProvider } from '~/components/events/page/SignupActionsProvider';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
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

import { toast } from 'sonner';

const recheck = vi.fn();

function mutation() {
  return { mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false };
}

const signupActions = new Proxy(
  {},
  {
    get: (_target, key) =>
      key === 'recheck' ? { ...mutation(), mutateAsync: recheck } : mutation(),
  },
) as unknown as ReturnType<typeof useSignupActionMutations>;

const reason = {
  code: 'steam_id_missing',
  severity: 'needs_approval',
  rule: 'require-steam-id',
  message: 'This event requires a Steam friend ID on your profile.',
  fix: null,
  fixes: [],
  params: {},
};

function signup(id: number, overrides: Partial<EventSignupType> = {}) {
  return {
    id,
    event: 1,
    user: id + 100,
    username: `user_${id + 100}`,
    user_avatar: null,
    user_data: null,
    dota_profile: null,
    status: 'pending_approval',
    holds_seat: false,
    waitlist_position: null,
    org_user_mmr: null,
    unmet_requirements: ['steam_id_missing'],
    eligibility_reasons: [reason],
    ...overrides,
  } as unknown as EventSignupType;
}

const event = {
  id: 1,
  organization: 1,
  auto_approve: true,
  staff_reason_policy: undefined,
} as unknown as EventType;

function renderTab(signups: EventSignupType[], isAdmin: boolean) {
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
  vi.clearAllMocks();
});

describe('EventSignupsTab pending reasons', () => {
  it('lets staff open the reasons and re-check them', async () => {
    recheck.mockResolvedValue({ ...signup(4), eligibility_reasons: [] });
    renderTab([signup(4)], true);
    fireEvent.click(screen.getByTestId('signup-hold-reason-4'));
    expect(screen.getByTestId('pending-reasons-4')).toHaveTextContent(
      'This event requires a Steam friend ID on your profile.',
    );
    fireEvent.click(screen.getByTestId('signup-recheck-4'));
    await waitFor(() => expect(recheck).toHaveBeenCalledWith({ id: 4 }));
    await waitFor(() =>
      expect(toast.success).toHaveBeenCalledWith(
        'Re-checked: no unmet rules. Approve when ready.',
      ),
    );
  });

  it('reports a failed re-check', async () => {
    recheck.mockRejectedValue({ response: { data: { error: 'Nope' } } });
    renderTab([signup(5)], true);
    fireEvent.click(screen.getByTestId('signup-hold-reason-5'));
    fireEvent.click(screen.getByTestId('signup-recheck-5'));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('Nope'));
  });

  it('shows members no reasons or re-check', () => {
    renderTab([signup(6)], false);
    expect(screen.getByTestId('event-signup-status-6')).toBeInTheDocument();
    expect(screen.queryByTestId('signup-hold-reason-6')).toBeNull();
    expect(screen.queryByTestId('signup-recheck-6')).toBeNull();
  });
});
