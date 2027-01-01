// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { SignupActionsProvider } from '~/components/events/page/SignupActionsProvider';
import type { RosterEntry } from '~/components/events/rosters.generated';
import type { EventSignupType, EventType } from '~/components/events/schemas';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { useSignupActionMutations } from '~/hooks/useEvent';
import { resetGameType } from '~/test-utils/gameType';

import { BoardRow, type BoardRowPlace } from '../BoardRow';
import type { BoardRowContext } from '../placeOptions';
import { defaultPlace, type PlaceOption } from '../placeOptions';
import { makeEntry, makeSignup } from './rosterBoardFixtures';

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

const signupActions = new Proxy(
  {},
  { get: () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false }) },
) as unknown as ReturnType<typeof useSignupActionMutations>;

const event = {
  id: 1,
  organization: 1,
  auto_approve: true,
  timezone: 'UTC',
  staff_reason_policy: undefined,
} as unknown as EventType;

function Harness({
  isAdmin,
  signups,
  children,
}: {
  isAdmin: boolean;
  signups: EventSignupType[];
  children: ReactNode;
}) {
  return (
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MemoryRouter>
          <SignupActionsProvider
            event={event}
            isAdmin={isAdmin}
            signupActions={signupActions}
            signups={signups}
            currentUserId={1}
            onShowHistory={isAdmin ? vi.fn() : undefined}
          >
            {children}
          </SignupActionsProvider>
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>
  );
}

type Row = {
  entry: RosterEntry;
  signup?: EventSignupType;
  context?: BoardRowContext;
  rank?: number;
  place?: BoardRowPlace;
  extraBadgeLabels?: string[];
};

function renderRows(rows: Row[], isAdmin = true) {
  const signups = rows.flatMap((r) => (r.signup ? [r.signup] : []));
  render(
    <Harness isAdmin={isAdmin} signups={signups}>
      {rows.map((r) => (
        <BoardRow
          key={r.entry.signup}
          entry={r.entry}
          signup={r.signup}
          context={r.context ?? 'main'}
          rank={r.rank}
          isAdmin={isAdmin}
          place={r.place}
          extraBadgeLabels={r.extraBadgeLabels}
        />
      ))}
    </Harness>,
  );
}

function row(
  entryOverrides: Partial<RosterEntry> = {},
  signupOverrides: Partial<EventSignupType> = {},
  context: BoardRowContext = 'main',
): Row {
  const entry = makeEntry(entryOverrides);
  return { entry, signup: makeSignup(entry, signupOverrides), context };
}

function option(id: string): PlaceOption {
  return { id, label: `Option ${id}`, run: vi.fn() };
}

function openMenu(testId: string) {
  fireEvent.pointerDown(screen.getByTestId(testId), {
    button: 0,
    ctrlKey: false,
  });
}

afterEach(() => {
  cleanup();
  resetGameType();
});

describe('BoardRow', () => {
  it('keeps every mixed row at h-14 with an h-5 badge line', () => {
    const rows = [
      row({ commitment: 'maybe' }),
      row({ status: 'waitlisted' }, { placement: 'awaiting_sort' }, 'awaiting'),
      row(
        { status: 'pending_approval' },
        { unmet_requirements: ['steam_id_missing'] },
      ),
      row({ forced: true, placement_locked: true }),
    ];
    renderRows(rows);
    for (const r of rows) {
      const id = r.entry.signup;
      expect(screen.getByTestId(`board-row-${id}`)).toHaveClass('h-14');
      expect(screen.getByTestId(`event-signup-status-${id}`)).toHaveClass(
        'h-5',
        'overflow-hidden',
        'flex-nowrap',
      );
    }
    const [maybe, held, , marked] = rows.map((r) => r.entry.signup);
    expect(screen.getByTestId(`signup-maybe-${maybe}`)).toBeInTheDocument();
    expect(
      screen.getByTestId(`signup-placement-hold-${held}`),
    ).toBeInTheDocument();
    expect(screen.getByTestId(`signup-forced-${marked}`)).toBeInTheDocument();
    expect(
      screen.getByTestId(`signup-staff-placed-${marked}`),
    ).toBeInTheDocument();
  });

  it('shows members no action area and keeps the height', () => {
    const r = row({ status: 'waitlisted' }, {}, 'fill');
    renderRows(
      [
        {
          ...r,
          place: {
            options: [option('a')],
            disabledHint: '',
            onPlace: vi.fn(),
          },
        },
      ],
      false,
    );
    const id = r.entry.signup;
    expect(screen.getByTestId(`board-row-${id}`)).toHaveClass('h-14');
    expect(screen.queryByTestId(`board-row-menu-${id}`)).toBeNull();
    expect(screen.queryByTestId(`board-place-${id}`)).toBeNull();
    expect(
      screen.queryByTestId(`signup-history-btn-user-${r.entry.user}`),
    ).toBeNull();
  });

  it('puts the state badge in the status line', () => {
    const r = row({ status: 'pending_approval' });
    renderRows([r]);
    expect(
      screen.getByTestId(`event-signup-status-${r.entry.signup}`),
    ).toHaveTextContent('Pending');
    expect(
      screen.getByTestId(`event-signup-row-${r.entry.signup}`),
    ).toBeInTheDocument();
  });

  it('wraps avatar and name in the profile trigger', () => {
    const r = row();
    renderRows([r]);
    const rowEl = screen.getByTestId(`board-row-${r.entry.signup}`);
    const triggers = within(rowEl).getAllByRole('button', {
      name: /^View profile for/,
    });
    expect(triggers).toHaveLength(2);
    expect(triggers[1]).toHaveTextContent(`player-${r.entry.user}`);
  });

  it('keeps History inline and lists the rest as menu items', async () => {
    const r = row({ status: 'pending_approval' });
    renderRows([r]);
    const id = r.entry.signup;
    expect(
      screen.getByTestId(`signup-history-btn-user-${r.entry.user}`),
    ).toBeVisible();
    expect(screen.queryByTestId(`approve-signup-${id}`)).toBeNull();
    openMenu(`board-row-menu-${id}`);
    const approve = await screen.findByTestId(`approve-signup-${id}`);
    expect(approve).toHaveAttribute('role', 'menuitem');
    expect(screen.getByTestId(`signup-remove-${id}`)).toHaveAttribute(
      'role',
      'menuitem',
    );
    expect(
      screen.getAllByTestId(`signup-history-btn-user-${r.entry.user}`),
    ).toHaveLength(1);
  });

  it('shows the held approve hint on the disabled menu item', async () => {
    const r = row(
      { status: 'waitlisted' },
      { placement: 'out_of_range' },
      'out_of_range',
    );
    renderRows([r]);
    const id = r.entry.signup;
    openMenu(`board-row-menu-${id}`);
    const approve = await screen.findByTestId(`approve-signup-${id}`);
    expect(approve).toHaveAttribute('data-disabled');
    expect(
      within(approve).getByTestId(`approve-held-hint-${id}`),
    ).toHaveTextContent('Place them on a roster before approving.');
    expect(approve).toHaveClass('data-[disabled]:opacity-100');
    expect(
      within(approve).getByTestId(`approve-held-hint-${id}`),
    ).not.toHaveClass('group-data-[disabled]:opacity-50');
  });
});

describe('BoardRow Sort / Place', () => {
  function placeRow(place: BoardRowPlace) {
    const r = row({ status: 'waitlisted' }, {}, 'fill');
    renderRows([{ ...r, place }]);
    return r;
  }

  it('disables the button with no options and calls nothing', () => {
    const onPlace = vi.fn();
    const r = placeRow({
      options: [],
      disabledHint: 'No open seat on this roster.',
      onPlace,
    });
    const button = screen.getByTestId(`board-place-${r.entry.signup}`);
    expect(button).toBeDisabled();
    fireEvent.click(button);
    openMenu(`board-place-${r.entry.signup}`);
    expect(onPlace).not.toHaveBeenCalled();
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('hands a custom onPlace the signup, entry and options', () => {
    const onPlace = vi.fn();
    const options = [option('a'), option('b')];
    const r = placeRow({ options, disabledHint: '', onPlace });
    fireEvent.click(screen.getByTestId(`board-place-${r.entry.signup}`));
    expect(onPlace).toHaveBeenCalledExactlyOnceWith(r.signup, r.entry, options);
    expect(options[0].run).not.toHaveBeenCalled();
    expect(options[1].run).not.toHaveBeenCalled();
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('runs the only option under defaultPlace', () => {
    const only = option('a');
    const r = placeRow({
      options: [only],
      disabledHint: '',
      onPlace: defaultPlace,
    });
    fireEvent.click(screen.getByTestId(`board-place-${r.entry.signup}`));
    expect(only.run).toHaveBeenCalledOnce();
  });

  it('opens the option menu under defaultPlace with several options', async () => {
    const options = [option('a'), option('b')];
    const r = placeRow({ options, disabledHint: '', onPlace: defaultPlace });
    openMenu(`board-place-${r.entry.signup}`);
    expect(await screen.findByTestId('board-place-option-a')).toBeVisible();
    expect(screen.getByTestId('board-place-option-b')).toBeVisible();
    expect(options[0].run).not.toHaveBeenCalled();
  });

  it('shows no Sort / Place on main rows', () => {
    const r = row();
    renderRows([
      {
        ...r,
        place: { options: [option('a')], disabledHint: '', onPlace: vi.fn() },
      },
    ]);
    expect(screen.queryByTestId(`board-place-${r.entry.signup}`)).toBeNull();
  });
});

describe('BoardRow times', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows relative times with the absolute time in the row title', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2027-01-03T12:00:00Z'));
    const r = row({
      status: 'waitlisted',
      signed_up_at: '2027-01-01T12:00:00Z',
      placed_at: '2027-01-03T11:00:00Z',
    });
    renderRows([{ ...r, extraBadgeLabels: ['MMR 4200', 'Conduct ok'] }]);
    const id = r.entry.signup;
    expect(screen.getByTestId(`board-signed-up-at-${id}`)).toHaveTextContent(
      '2d',
    );
    expect(screen.getByTestId(`board-placed-at-${id}`)).toHaveTextContent('1h');
    const title = screen.getByTestId(`board-row-${id}`).getAttribute('title');
    expect(title).toContain('MMR 4200');
    expect(title).toContain('Conduct ok');
    expect(title).toMatch(/Signed up .*2027/);
    expect(title).toMatch(/Placed .*2027/);
  });

  const dateTimeIn = (testId: string) =>
    screen.getByTestId(testId).querySelector('time')?.getAttribute('dateTime');

  it('shows the original sign-up time on awaiting rows', () => {
    const r = row(
      { status: 'waitlisted', signed_up_at: '2027-01-01T12:00:00Z' },
      {
        placement: 'awaiting_sort',
        first_signed_up_at: '2026-12-30T08:00:00Z',
      },
      'awaiting',
    );
    renderRows([r]);
    expect(dateTimeIn(`board-signed-up-at-${r.entry.signup}`)).toBe(
      '2026-12-30T08:00:00Z',
    );
  });

  it('shows the entry sign-up time on fill rows', () => {
    const r = row(
      { status: 'waitlisted', signed_up_at: '2027-01-01T12:00:00Z' },
      { first_signed_up_at: '2026-12-30T08:00:00Z' },
      'fill',
    );
    renderRows([r]);
    expect(dateTimeIn(`board-signed-up-at-${r.entry.signup}`)).toBe(
      '2027-01-01T12:00:00Z',
    );
  });

  it('shows placed_at, or a dash when null', () => {
    const placed = row({ placed_at: '2027-01-01T12:05:00Z' });
    const unplaced = row({ placed_at: null });
    renderRows([placed, unplaced]);
    expect(dateTimeIn(`board-placed-at-${placed.entry.signup}`)).toBe(
      '2027-01-01T12:05:00Z',
    );
    expect(
      screen.getByTestId(`board-placed-at-${unplaced.entry.signup}`),
    ).toHaveTextContent('—');
  });

  it('renders a row without its signup and without actions', () => {
    const entry = makeEntry({ status: 'waitlisted' });
    renderRows([
      {
        entry,
        context: 'fill',
        place: { options: [option('a')], disabledHint: '', onPlace: vi.fn() },
      },
    ]);
    const rowEl = screen.getByTestId(`board-row-${entry.signup}`);
    expect(rowEl).toHaveClass('h-14');
    expect(rowEl).toHaveTextContent(`player-${entry.user}`);
    expect(screen.queryByTestId(`board-place-${entry.signup}`)).toBeNull();
    expect(screen.queryByTestId(`board-row-menu-${entry.signup}`)).toBeNull();
  });
});
