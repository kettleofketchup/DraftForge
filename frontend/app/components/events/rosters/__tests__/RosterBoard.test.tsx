// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { getRosterView } from '~/components/api/eventsAPI';
import { discordColorHex } from '~/components/discord/colors';
import { SignupActionsProvider } from '~/components/events/page/SignupActionsProvider';
import type {
  RosterEntry,
  RosterView,
} from '~/components/events/rosters.generated';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { ConductMemberLookup, ForecastMember } from '~/features/conduct';
import type { ActiveRestriction } from '~/features/rsvp-restrictions';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

import type { PlaceHandler, PlaceOptionsFn } from '../placeOptions';
import { RosterBoard } from '../RosterBoard';
import {
  makeEntry,
  makeRoster,
  makeSeat,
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

const getView = vi.mocked(getRosterView);

const signupActions = new Proxy(
  {},
  { get: () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }) },
) as unknown as ReturnType<typeof useSignupActionMutations>;

const baseEvent = {
  id: 7,
  organization: 1,
  auto_approve: true,
  timezone: 'UTC',
  state: 'signups_open',
  signup_close_mode: 'roll_call',
  staff_reason_policy: undefined,
  rosters: [],
} as unknown as EventType;

function entriesOf(view: RosterView): RosterEntry[] {
  return [
    ...view.rosters.flatMap((r) => [...r.main, ...r.fill]),
    ...view.awaiting_sort,
    ...view.out_of_range,
  ];
}

function renderBoard(
  view: RosterView | Error,
  {
    isAdmin = true,
    signups,
    onPlace,
    placeOptions,
    event = baseEvent,
    headerActions,
    conductMemberFor,
    restrictionFor,
  }: {
    isAdmin?: boolean;
    signups?: EventSignupType[];
    onPlace?: PlaceHandler;
    placeOptions?: PlaceOptionsFn;
    event?: EventType;
    headerActions?: ReactNode;
    conductMemberFor?: ConductMemberLookup;
    restrictionFor?: (userId: number) => ActiveRestriction | undefined;
  } = {},
) {
  if (view instanceof Error) getView.mockRejectedValue(view);
  else getView.mockResolvedValue(view);
  const rows =
    signups ??
    (view instanceof Error ? [] : entriesOf(view).map((e) => makeSignup(e)));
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
            signups={rows}
            currentUserId={1}
            onShowHistory={isAdmin ? vi.fn() : undefined}
          >
            <RosterBoard
              event={event}
              signups={rows}
              isAdmin={isAdmin}
              onPlace={onPlace}
              placeOptions={placeOptions}
              headerActions={headerActions}
              conductMemberFor={conductMemberFor}
              restrictionFor={restrictionFor}
            />
          </SignupActionsProvider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return client;
}

const board = () => screen.findByTestId('roster-board');

beforeEach(() => getView.mockReset());
afterEach(() => {
  cleanup();
  resetGameType();
});

describe('RosterBoard', () => {
  it('renders a single roster with no gates like today', async () => {
    const main = [makeEntry(), makeEntry()];
    const fill = [1, 2, 3].map(() => makeEntry({ status: 'waitlisted' }));
    renderBoard(
      makeView({
        rosters: [
          makeRoster({ key: 'main', name: 'Main', main, fill, open_seats: 0 }),
        ],
      }),
      { isAdmin: false },
    );
    const root = await board();
    expect(within(root).getByText('Sign Ups')).toBeTruthy();
    const fillCol = screen.getByTestId('roster-fill-main');
    expect(
      within(fillCol)
        .getAllByTestId(/^signup-rank-/)
        .map((el) => el.textContent),
    ).toEqual(['#1', '#2', '#3']);
    expect(
      within(fillCol)
        .getAllByTestId(/^board-row-\d+$/)
        .map((el) => el.dataset.testid),
    ).toEqual(fill.map((e) => `board-row-${e.signup}`));
    expect(root.querySelector('[data-testid^="roster-fill-tier-"]')).toBeNull();
    expect(root.querySelector('[data-testid^="roster-priority-"]')).toBeNull();
    expect(root.querySelector('[data-testid^="roster-held-"]')).toBeNull();
    expect(screen.queryByTestId('roster-awaiting-panel')).toBeNull();
    expect(screen.queryByTestId('roster-out-of-range-panel')).toBeNull();
    expect(screen.getByTestId('roster-main-count-main').textContent).toBe(
      '2/10 · 0 open',
    );
    expect(screen.getByTestId('roster-fill-count-main').textContent).toBe('3');
  });

  it('renders one section per roster headed by its name', async () => {
    renderBoard(
      makeView({
        rosters: [
          makeRoster({ key: 'upper', name: 'Upper', main: [makeEntry()] }),
          makeRoster({
            key: 'lower',
            name: 'Lower',
            main: [makeEntry(), makeEntry()],
            fill: [makeEntry({ status: 'waitlisted' })],
          }),
        ],
      }),
    );
    await board();
    expect(
      within(screen.getByTestId('roster-upper')).getByText('Upper'),
    ).toBeTruthy();
    expect(
      within(screen.getByTestId('roster-lower')).getByText('Lower'),
    ).toBeTruthy();
    expect(screen.getByTestId('roster-main-count-lower').textContent).toBe(
      '2/10 · 10 open',
    );
    expect(screen.getByTestId('roster-fill-count-upper').textContent).toBe('0');
    expect(screen.getByTestId('roster-fill-count-lower').textContent).toBe('1');
    expect(screen.queryByText('Sign Ups')).toBeNull();
  });

  it('groups fill by tier with headings and no per-row tier badge', async () => {
    const fill = [0, 0, 1, 2].map((tier) =>
      makeEntry({ status: 'waitlisted', fill_tier: tier }),
    );
    renderBoard(makeView({ rosters: [makeRoster({ key: 'main', fill })] }));
    await board();
    const col = screen.getByTestId('roster-fill-main');
    for (const tier of [0, 1, 2]) {
      const group = within(col).getByTestId(`roster-fill-tier-main-${tier}`);
      expect(within(group).getByText(`+${tier}`)).toBeTruthy();
    }
    expect(
      within(screen.getByTestId('roster-fill-tier-main-2')).getByTestId(
        `signup-rank-${fill[3].signup}`,
      ).textContent,
    ).toBe('#4');
    expect(col.querySelector('[data-testid^="signup-tier-"]')).toBeNull();
  });

  it('puts held tiles in Main and priority seats only in the rail', async () => {
    const occupant = makeEntry({
      seat_kind: 'priority',
      in_special_seat: true,
    });
    const regular = makeEntry();
    const prioritySeat = makeSeat({
      kind: 'priority',
      role_id: '111',
      role_name: 'Support',
      role_color: 0x3498db,
      signup: occupant.signup,
    });
    const captain = makeSeat({ kind: 'captain' });
    const held = makeSeat({ kind: 'held', held_for_note: 'coach' });
    renderBoard(
      makeView({
        rosters: [
          makeRoster({
            key: 'main',
            main: [occupant, regular],
            seats: [prioritySeat, captain],
            held: [held],
          }),
        ],
      }),
    );
    await board();
    const main = screen.getByTestId('roster-main-main');
    const heldGroup = within(main).getByTestId('roster-held-main');
    expect(
      within(heldGroup).getByTestId(`roster-seat-tile-${held.id}`),
    ).toBeTruthy();
    expect(
      within(main).getByTestId(`roster-seat-tile-${captain.id}`),
    ).toBeTruthy();
    expect(
      within(main).queryByTestId(`roster-seat-tile-${prioritySeat.id}`),
    ).toBeNull();
    expect(
      within(main).queryByTestId(`board-row-${occupant.signup}`),
    ).toBeNull();
    expect(
      within(main).getByTestId(`board-row-${regular.signup}`),
    ).toBeTruthy();
    const rail = screen.getByTestId('roster-priority-main');
    expect(
      within(rail).getByTestId(`board-row-${occupant.signup}`),
    ).toBeTruthy();
    expect(screen.getAllByTestId(`board-row-${occupant.signup}`)).toHaveLength(
      1,
    );
  });

  it('lets staff release an occupied priority seat from the rail', async () => {
    const occupant = makeEntry({
      seat_kind: 'priority',
      in_special_seat: true,
    });
    const taken = makeSeat({
      kind: 'priority',
      role_id: '111',
      role_name: 'Support',
      signup: occupant.signup,
    });
    const open = makeSeat({ kind: 'priority', role_id: '111' });
    const captain = makeSeat({ kind: 'captain' });
    renderBoard(
      makeView({
        rosters: [
          makeRoster({
            key: 'main',
            main: [occupant],
            seats: [taken, open, captain],
          }),
        ],
      }),
    );
    await board();
    const group = screen.getByTestId('roster-priority-main-111');
    expect(
      within(group).getByTestId(`roster-seat-release-${taken.id}`),
    ).toBeTruthy();
    expect(
      within(group).getByTestId(`roster-seat-grant-${open.id}`),
    ).toBeTruthy();
    const row = within(group).getByTestId(`board-row-${occupant.signup}`);
    expect(
      within(row).getByTestId(`roster-seat-chip-${taken.id}`),
    ).toBeTruthy();
    expect(screen.getByTestId('roster-seats-count').textContent).toBe(
      '0 of 1 filled',
    );
  });

  it('heads priority groups by role name with a role colour swatch', async () => {
    renderBoard(
      makeView({
        rosters: [
          makeRoster({
            key: 'main',
            seats: [
              makeSeat({
                kind: 'priority',
                role_id: '1',
                role_name: 'Support',
                role_color: 0x3498db,
              }),
              makeSeat({ kind: 'priority', role_id: '2', role_name: 'Carry' }),
            ],
          }),
        ],
      }),
    );
    await board();
    const support = screen.getByTestId('roster-priority-main-1');
    expect(within(support).getByText('Support')).toBeTruthy();
    const swatch = within(support).getByTestId('roster-priority-swatch-main-1');
    expect(swatch.style.backgroundColor).toBe(
      hexToRgb(discordColorHex(0x3498db)!),
    );
    const carrySwatch = within(
      screen.getByTestId('roster-priority-main-2'),
    ).getByTestId('roster-priority-swatch-main-2');
    expect(carrySwatch.className).toContain('bg-muted');
    expect(carrySwatch.style.backgroundColor).toBe('');
  });

  it('falls back to Priority N headings when names and labels are blank', async () => {
    renderBoard(
      makeView({
        rosters: [
          makeRoster({
            key: 'main',
            seats: [
              makeSeat({ kind: 'priority', role_id: '1' }),
              makeSeat({ kind: 'priority', role_id: '2' }),
            ],
          }),
        ],
      }),
    );
    await board();
    expect(
      within(screen.getByTestId('roster-priority-main-1')).getByText(
        'Priority 1',
      ),
    ).toBeTruthy();
    expect(
      within(screen.getByTestId('roster-priority-main-2')).getByText(
        'Priority 2',
      ),
    ).toBeTruthy();
  });

  it('groups blank-role priority seats once under a distinct heading', async () => {
    renderBoard(
      makeView({
        rosters: [
          makeRoster({
            key: 'main',
            seats: [
              makeSeat({ kind: 'priority', role_id: '' }),
              makeSeat({ kind: 'priority', role_id: '' }),
              makeSeat({
                kind: 'priority',
                role_id: '9',
                role_name: 'Priority 1',
              }),
            ],
          }),
        ],
      }),
    );
    await board();
    expect(screen.getAllByTestId('roster-priority-main-none')).toHaveLength(1);
    const headings = screen
      .getAllByTestId(/^roster-priority-heading-main-/)
      .map((el) => el.textContent);
    expect(headings).toHaveLength(2);
    expect(new Set(headings).size).toBe(2);
  });

  it('shows holding panels to members without staff actions', async () => {
    const awaiting = makeEntry({ status: 'waitlisted' });
    const out = makeEntry({ status: 'waitlisted' });
    renderBoard(makeView({ awaiting_sort: [awaiting], out_of_range: [out] }), {
      isAdmin: false,
    });
    await board();
    const awaitingPanel = screen.getByTestId('roster-awaiting-panel');
    expect(within(awaitingPanel).getByText('Awaiting sort')).toBeTruthy();
    expect(screen.getByTestId('roster-awaiting-count').textContent).toBe('1');
    expect(
      within(awaitingPanel).getByTestId(`board-row-${awaiting.signup}`),
    ).toBeTruthy();
    const outPanel = screen.getByTestId('roster-out-of-range-panel');
    expect(within(outPanel).getByText('Out of range')).toBeTruthy();
    expect(screen.getByTestId('roster-out-of-range-count').textContent).toBe(
      '1',
    );
    expect(document.querySelector('[data-testid^="board-place-"]')).toBeNull();
    expect(
      document.querySelector('[data-testid^="board-row-menu-"]'),
    ).toBeNull();
  });

  it('threads onPlace to rows and never runs the option itself', async () => {
    const waiting = makeEntry({ status: 'waitlisted' });
    const view = makeView({
      rosters: [makeRoster({ key: 'main', fill: [waiting] })],
    });
    const run = vi.fn();
    const options = [{ id: 'x', label: 'Do it', run }];
    const onPlace = vi.fn();
    const signups = [makeSignup(waiting)];
    renderBoard(view, {
      onPlace,
      placeOptions: () => options,
      signups,
    });
    await board();
    fireEvent.click(screen.getByTestId(`board-place-${waiting.signup}`));
    expect(onPlace).toHaveBeenCalledTimes(1);
    expect(onPlace).toHaveBeenCalledWith(signups[0], waiting, options);
    expect(run).not.toHaveBeenCalled();
  });

  it('omits Approve when the row approve action is disabled', async () => {
    const waiting = makeEntry({ status: 'waitlisted' });
    const view = makeView({
      rosters: [makeRoster({ key: 'main', fill: [waiting], open_seats: 3 })],
    });
    const placeOptions = vi.fn<PlaceOptionsFn>(() => []);
    renderBoard(view, {
      placeOptions,
      signups: [makeSignup(waiting, { placement: 'awaiting_sort' })],
    });
    await board();
    expect(placeOptions).toHaveBeenCalled();
    expect(placeOptions.mock.calls[0][3].approve).toBeUndefined();
    cleanup();
    placeOptions.mockClear();
    renderBoard(view, { placeOptions, signups: [makeSignup(waiting)] });
    await board();
    expect(placeOptions.mock.calls[0][3].approve).toBeTypeOf('function');
  });

  it('disables Sort / Place on an awaiting row when nothing can be placed', async () => {
    const awaiting = makeEntry({ status: 'waitlisted' });
    renderBoard(makeView({ awaiting_sort: [awaiting] }));
    await board();
    const button = screen.getByTestId(`board-place-${awaiting.signup}`);
    expect((button as HTMLButtonElement).disabled).toBe(true);
    fireEvent.pointerDown(button, { button: 0, ctrlKey: false });
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('grants an open seat on another roster with the member preselected', async () => {
    const awaiting = makeEntry({ status: 'waitlisted' });
    const sponsor = makeSeat({ kind: 'reserved', label: 'Sponsor' });
    renderBoard(
      makeView({
        rosters: [
          makeRoster({ key: 'upper', name: 'Upper' }),
          makeRoster({ key: 'lower', name: 'Lower', seats: [sponsor] }),
        ],
        awaiting_sort: [awaiting],
      }),
    );
    await board();
    const button = screen.getByTestId(`board-place-${awaiting.signup}`);
    expect((button as HTMLButtonElement).disabled).toBe(false);
    fireEvent.focus(button);
    fireEvent.click(button);
    const dialog = await screen.findByTestId('grant-seat-dialog');
    expect(within(dialog).getByText('Grant Sponsor seat')).toBeTruthy();
    expect(within(dialog).getByTestId('grant-seat-picked').textContent).toBe(
      `player-${awaiting.user}`,
    );
    fireEvent.change(within(dialog).getByTestId('grant-seat-reason'), {
      target: { value: 'Pick' },
    });
    await waitFor(() =>
      expect(
        (within(dialog).getByTestId('grant-seat-confirm') as HTMLButtonElement)
          .disabled,
      ).toBe(false),
    );
  });

  it('labels a held-row grant option with the roster and seat', async () => {
    const awaiting = makeEntry({ status: 'waitlisted' });
    const sponsor = makeSeat({ kind: 'reserved', label: 'Sponsor' });
    const captain = makeSeat({ kind: 'captain' });
    renderBoard(
      makeView({
        rosters: [
          makeRoster({ key: 'upper', name: 'Upper', seats: [captain] }),
          makeRoster({ key: 'lower', name: 'Lower', seats: [sponsor] }),
        ],
        awaiting_sort: [awaiting],
      }),
    );
    await board();
    fireEvent.pointerDown(
      screen.getByTestId(`board-place-${awaiting.signup}`),
      { button: 0, ctrlKey: false },
    );
    expect(
      (await screen.findByTestId(`board-place-option-grant-${sponsor.id}`))
        .textContent,
    ).toBe('Grant seat: Lower · Sponsor');
  });

  it('shows Hold seat in the Main header even with no seats', async () => {
    renderBoard(
      makeView({ rosters: [makeRoster({ key: 'main', main: [makeEntry()] })] }),
      { headerActions: <span data-testid="header-action">Add</span> },
    );
    await board();
    const main = screen.getByTestId('roster-main-main');
    const hold = within(main).getByTestId('roster-seat-hold-main');
    expect(hold.closest('[data-testid="roster-seats-panel"]')).not.toBeNull();
    expect(document.querySelector('[data-testid^="roster-held-"]')).toBeNull();
    expect(screen.getByTestId('header-action')).toBeTruthy();
  });

  it('hides Hold seat from members and outside placeable states', async () => {
    const view = makeView({ rosters: [makeRoster({ key: 'main' })] });
    renderBoard(view, { isAdmin: false });
    await board();
    expect(screen.queryByTestId('roster-seat-hold-main')).toBeNull();
    cleanup();
    renderBoard(view, {
      event: { ...baseEvent, state: 'completed' } as EventType,
    });
    await board();
    expect(screen.queryByTestId('roster-seat-hold-main')).toBeNull();
  });

  it('renders a row without actions when its signup is missing', async () => {
    const present = makeEntry({ status: 'waitlisted' });
    const missing = makeEntry({ status: 'waitlisted' });
    renderBoard(
      makeView({
        rosters: [makeRoster({ key: 'main', fill: [present, missing] })],
      }),
      { signups: [makeSignup(present)] },
    );
    await board();
    const row = screen.getByTestId(`board-row-${missing.signup}`);
    expect(row.className).toContain('h-14');
    expect(within(row).queryByTestId(/^board-place-/)).toBeNull();
    expect(within(row).queryByTestId(/^board-row-menu-/)).toBeNull();
    expect(screen.getByTestId(`board-place-${present.signup}`)).toBeTruthy();
  });

  it('shows a loading skeleton, then an error with retry', async () => {
    renderBoard(new Error('boom'));
    expect(screen.getByTestId('roster-board-loading')).toBeTruthy();
    const error = await screen.findByTestId('roster-board-error');
    const retry = within(error).getByTestId('roster-board-retry');
    getView.mockResolvedValue(makeView());
    fireEvent.click(retry);
    expect(await screen.findByTestId('roster-board')).toBeTruthy();
    expect(getView).toHaveBeenCalledTimes(2);
  });

  it('keeps the board and shows a notice when a refetch fails', async () => {
    const client = renderBoard(
      makeView({ rosters: [makeRoster({ key: 'main', main: [makeEntry()] })] }),
    );
    await board();
    expect(screen.queryByTestId('roster-board-stale')).toBeNull();
    getView.mockRejectedValueOnce(new Error('refetch'));
    await act(() => client.refetchQueries());
    const notice = await screen.findByTestId('roster-board-stale');
    expect(within(notice).getByTestId('roster-board-stale-retry')).toBeTruthy();
    expect(screen.queryByTestId('roster-board-error')).toBeNull();
    expect(screen.getByTestId('roster-main-main')).toBeTruthy();
    expect(getView).toHaveBeenCalledTimes(2);
  });

  it('keeps every row in a mixed column at h-14', async () => {
    const main = [
      makeEntry({ commitment: 'maybe' }),
      makeEntry({ forced: true, placement_locked: true }),
      makeEntry({ status: 'pending_approval' }),
    ];
    renderBoard(makeView({ rosters: [makeRoster({ key: 'main', main })] }));
    await board();
    const rows = within(screen.getByTestId('roster-main-main')).getAllByTestId(
      /^board-row-\d+$/,
    );
    expect(rows).toHaveLength(3);
    for (const row of rows) expect(row.className).toContain('h-14');
  });

  it('puts staff badges on seated and waitlisted rows and in the row title', async () => {
    const held = makeEntry({ status: 'pending_approval' });
    const waiting = makeEntry({ status: 'waitlisted' });
    const signups = [
      makeSignup(held, {
        unmet_requirements: ['profile_incomplete'],
        friend_id_status: 'unconfirmed',
      }),
      makeSignup(waiting),
    ];
    const member = {
      show_rate: 0.8,
      status: 'ranked',
      tier: 'require_approval',
    } as unknown as ForecastMember;
    renderBoard(
      makeView({
        rosters: [makeRoster({ key: 'main', main: [held], fill: [waiting] })],
      }),
      {
        signups,
        conductMemberFor: () => member,
        restrictionFor: (pk) =>
          pk === waiting.user
            ? ({ expires_at: null } as ActiveRestriction)
            : undefined,
      },
    );
    await board();
    const heldRow = screen.getByTestId(`board-row-${held.signup}`);
    expect(
      within(heldRow).getByTestId(`signup-hold-reason-${held.signup}`),
    ).toHaveTextContent('At last check: Profile incomplete');
    expect(
      within(heldRow).getByTestId(
        `signup-friend-id-unconfirmed-${held.signup}`,
      ),
    ).toBeTruthy();
    expect(within(heldRow).getByTestId('conduct-badge')).toBeTruthy();
    expect(heldRow.title).toContain('At last check: Profile incomplete');
    expect(heldRow.title).toContain('Needs approval');
    const waitRow = screen.getByTestId(`board-row-${waiting.signup}`);
    expect(within(waitRow).getByTestId('rsvp-restriction-badge')).toBeTruthy();
    expect(waitRow.title).toContain('RSVP restricted');
    expect(waitRow.className).toContain('h-14');
  });

  it('keeps Friend ID and held-reason badges off rows for non-staff', async () => {
    const held = makeEntry({ status: 'pending_approval' });
    renderBoard(
      makeView({ rosters: [makeRoster({ key: 'main', main: [held] })] }),
      {
        isAdmin: false,
        signups: [makeSignup(held, { friend_id_status: 'unconfirmed' })],
      },
    );
    await board();
    expect(
      screen.queryByTestId(`signup-hold-reason-${held.signup}`),
    ).toBeNull();
    expect(
      screen.queryByTestId(`signup-friend-id-unconfirmed-${held.signup}`),
    ).toBeNull();
  });
});

function hexToRgb(hex: string): string {
  const n = parseInt(hex.slice(1), 16);
  return `rgb(${(n >> 16) & 255}, ${(n >> 8) & 255}, ${n & 255})`;
}
