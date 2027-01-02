// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { getRosterView } from '~/components/api/eventsAPI';
import { SignupActionsProvider } from '~/components/events/page/SignupActionsProvider';
import type { EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

import { RosterBoard } from '../RosterBoard';
import {
  makeEntry,
  makeRoster,
  makeSignup,
  makeView,
} from './rosterBoardFixtures';

vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('~/components/events/MmrApprovalModal', () => ({
  MmrApprovalModal: () => null,
}));
vi.mock('~/hooks/useResolvedUsers', () => ({
  useResolvedUsers: (pks: number[]) =>
    pks.map((pk) => ({ pk, username: `player-${pk}` })),
}));
vi.mock('~/components/ui/shared-popover-context', () => ({
  useSharedPopoverActions: () => ({
    showPlayerPopover: vi.fn(),
    hidePopover: vi.fn(),
    scheduleHidePopover: vi.fn(),
    openPlayerModal: vi.fn(),
  }),
}));
vi.mock('~/components/api/eventsAPI', async (importOriginal) => ({
  ...(await importOriginal<typeof import('~/components/api/eventsAPI')>()),
  getRosterView: vi.fn(),
}));

const signupActions = new Proxy(
  {},
  { get: () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }) },
) as unknown as ReturnType<typeof useSignupActionMutations>;

const event = {
  id: 1,
  organization: 1,
  auto_approve: true,
  timezone: 'UTC',
  state: 'signups_open',
  signup_close_mode: 'roll_call',
  staff_reason_policy: undefined,
  rosters: [],
} as unknown as EventType;

const waiting = { status: 'waitlisted' } as const;
const upper4 = makeEntry({ signup: 4, ...waiting, fill_tier: 0 });
const lower5 = makeEntry({ signup: 5, ...waiting, fill_tier: 0 });
const lower2 = makeEntry({ signup: 2, ...waiting, fill_tier: 1 });
const awaiting1 = makeEntry({ signup: 1, ...waiting });
const outside3 = makeEntry({ signup: 3, ...waiting });

const view = makeView({
  rosters: [
    makeRoster({ key: 'upper', name: 'Upper', fill: [upper4] }),
    makeRoster({ key: 'lower', name: 'Lower', fill: [lower5, lower2] }),
  ],
  awaiting_sort: [awaiting1],
  out_of_range: [outside3],
});

const signups = [
  makeSignup(awaiting1, { placement: 'awaiting_sort' }),
  makeSignup(lower2, { placement: 'fill' }),
  makeSignup(outside3, { placement: 'out_of_range' }),
  makeSignup(upper4, { placement: 'fill' }),
  makeSignup(lower5, { placement: 'fill' }),
];

function renderBoard() {
  vi.mocked(getRosterView).mockResolvedValue(view);
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <TooltipProvider>
        <MemoryRouter>
          <SignupActionsProvider
            event={event}
            isAdmin
            signupActions={signupActions}
            signups={signups}
            currentUserId={1}
          >
            <RosterBoard event={event} signups={signups} isAdmin />
          </SignupActionsProvider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return screen.findByTestId('roster-board');
}

function openMenu(id: number) {
  fireEvent.pointerDown(screen.getByTestId(`board-row-menu-${id}`), {
    button: 0,
    ctrlKey: false,
  });
}

afterEach(() => {
  cleanup();
  resetGameType();
});

describe('RosterBoard waitlist holds', () => {
  it('ranks fill rows per roster and badges held rows instead', async () => {
    await renderBoard();
    expect(screen.getByTestId('signup-rank-4')).toHaveTextContent('#1');
    expect(screen.getByTestId('signup-rank-5')).toHaveTextContent('#1');
    expect(screen.getByTestId('signup-rank-2')).toHaveTextContent('#2');
    expect(
      within(screen.getByTestId('roster-fill-tier-lower-1')).getByTestId(
        'board-row-2',
      ),
    ).toBeTruthy();
    expect(screen.queryByTestId('signup-rank-1')).toBeNull();
    expect(screen.queryByTestId('signup-rank-3')).toBeNull();
    expect(screen.getByTestId('signup-placement-hold-1')).toHaveTextContent(
      'Awaiting roster',
    );
    expect(screen.getByTestId('signup-placement-hold-3')).toHaveTextContent(
      'Outside skill range',
    );
    expect(
      within(screen.getByTestId('event-signup-status-1')).queryByText(
        'Waitlisted',
      ),
    ).toBeNull();
    expect(screen.getByTestId('board-row-1').title).toContain('Waitlisted');
    expect(
      within(screen.getByTestId('roster-awaiting-panel')).getByTestId(
        'board-row-1',
      ),
    ).toBeTruthy();
    expect(
      within(screen.getByTestId('roster-out-of-range-panel')).getByTestId(
        'board-row-3',
      ),
    ).toBeTruthy();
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

  it.each([1, 3])('disables Approve on held row %i', async (id) => {
    await renderBoard();
    openMenu(id);
    const approve = await screen.findByTestId(`approve-signup-${id}`);
    expect(approve).toHaveAttribute('data-disabled');
    expect(
      within(approve).getByTestId(`approve-held-hint-${id}`),
    ).toBeInTheDocument();
  });

  it('keeps Approve on fill rows', async () => {
    await renderBoard();
    openMenu(4);
    const approve = await screen.findByTestId('approve-signup-4');
    expect(approve).not.toHaveAttribute('data-disabled');
    expect(screen.queryByTestId('approve-held-hint-4')).toBeNull();
  });
});
