// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { managedTeam } from '~/components/team/manage/__tests__/fixtures';
import {
  routeGets,
  stubRadix,
} from '~/components/team/manage/__tests__/manageDialogHarness';
import type { TeamType, TournamentType } from '~/components/tournament/types';
import {
  SharedPopoverProvider,
  useSharedPopoverActions,
} from '~/components/ui/shared-popover-context';
import { SharedPopoverRenderer } from '~/components/ui/shared-popover-renderer';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/components/user/types';
import { UserStrip } from '~/components/user/UserStrip';
import {
  NEXT_STATE_ID,
  STATE_ID,
  pinnedState,
  stateBody,
  stateWith,
} from '~/features/team-states/__tests__/fixtures';
import { pinnedReference } from '~/features/team-states/schemas';
import { toDisplayTeam } from '~/features/team-states/view';
import { useUserStore } from '~/store/userStore';
import { TeamStateDialog } from '../TeamPinnedDetail';
import { TeamPopoverTrigger } from '../TeamPopoverTrigger';
import { TeamTable } from '../teamTable/teamTable';

const axiosMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: axiosMock }));
vi.mock('~/components/user/positions', () => ({
  RolePositions: () => <span data-testid="role-positions" />,
}));
vi.mock('~/components/player/PlayerModal', () => ({ PlayerModal: () => null }));
vi.mock('~/components/teamdraft/TeamPositionCoverage', () => ({
  TeamPositionCoverageRow: () => <span data-testid="position-coverage" />,
}));

const user = (pk: number, username: string, mmr?: number) =>
  ({ pk, username, mmr }) as unknown as UserType;

const liveTeam = (overrides: Partial<TeamType> = {}): TeamType =>
  ({
    pk: 1,
    name: 'Renamed Today',
    captain: user(9, 'new_captain'),
    deputy_captain: null,
    members: [user(9, 'new_captain', 6000), user(4, 'north_member', 3000)],
    dropin_members: [],
    left_members: [],
    ...overrides,
  }) as unknown as TeamType;

const setStoreTeams = (teams: TeamType[]) =>
  useUserStore.setState({
    tournament: {
      pk: managedTeam.tournament!.pk,
      organization_pk: 7,
      league: 3,
      teams,
    } as unknown as TournamentType,
  });

let actions: ReturnType<typeof useSharedPopoverActions>;
function CaptureActions() {
  actions = useSharedPopoverActions();
  return null;
}

function wrap(children: React.ReactNode, client?: QueryClient) {
  const queryClient =
    client ??
    new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <TooltipProvider>
          <SharedPopoverProvider>
            <CaptureActions />
            {children}
            <SharedPopoverRenderer />
          </SharedPopoverProvider>
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const teamGets = () =>
  axiosMock.get.mock.calls.filter(([url]) => String(url).startsWith('/teams/'));

beforeAll(stubRadix);

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: user(50, 'viewer') });
  setStoreTeams([liveTeam()]);
  routeGets(axiosMock, { team: managedTeam, org: { pk: 7, admin_ids: [] } });
});

describe('pinned team detail through the shared popover', () => {
  it('stays pinned on popover → modal despite a different current team', async () => {
    render(
      wrap(
        <TeamPopoverTrigger reference={pinnedReference(pinnedState)}>
          <span>trigger</span>
        </TeamPopoverTrigger>,
      ),
    );
    const trigger = screen.getByRole('button', {
      name: /View Team North recorded roster/,
    });
    fireEvent.mouseEnter(trigger);
    const tooltip = await screen.findByRole('tooltip');
    expect(within(tooltip).getByText('Team North')).toBeTruthy();
    expect(within(tooltip).getByText(/Revision 7/)).toBeTruthy();
    expect(within(tooltip).queryByTestId('position-coverage')).toBeNull();

    fireEvent.click(tooltip);
    const modal = await screen.findByTestId('team-pinned-detail');
    expect(within(modal).getByText('Team North')).toBeTruthy();
    expect(within(modal).queryByText('Renamed Today')).toBeNull();
    expect(within(modal).getByTestId('pinned-captain').textContent).toContain(
      'north_captain',
    );
    expect(within(modal).getByTestId('pinned-deputy').textContent).toContain(
      'north_deputy',
    );
    expect(within(modal).getByTestId('pinned-total').textContent).toContain(
      '12,500',
    );
    expect(within(modal).getByText('Player #13')).toBeTruthy();
    expect(within(modal).getByTestId('pinned-row-13').textContent).toContain(
      '2,000',
    );
    expect(within(modal).queryByTestId('team-manage-button')).toBeNull();
    expect(within(modal).queryByTestId('role-positions')).toBeNull();
    expect(teamGets()).toHaveLength(0);
  });

  it('keeps the pinned modal when the live tournament is replaced', async () => {
    render(wrap(null));
    act(() => actions.openTeamModal(pinnedReference(pinnedState)));
    await screen.findByTestId('team-pinned-detail');
    act(() =>
      setStoreTeams([
        liveTeam({ name: 'Another Rename', members: [user(9, 'x', 1)] }),
      ]),
    );
    const modal = screen.getByTestId('team-pinned-detail');
    expect(within(modal).getByText('Team North')).toBeTruthy();
    expect(within(modal).queryByText('Another Rename')).toBeNull();
    expect(teamGets()).toHaveLength(0);
  });

  it('opens the live team only through the explicit View current action', async () => {
    render(wrap(null));
    act(() => actions.openTeamModal(pinnedReference(pinnedState)));
    const modal = await screen.findByTestId('team-pinned-detail');
    fireEvent.click(within(modal).getByTestId('pinned-view-current'));
    const live = await screen.findByTestId('team-modal');
    expect(within(live).getByText('Renamed Today')).toBeTruthy();
    await waitFor(() => expect(teamGets()).toHaveLength(1));
  });

  it('disables View current when the team no longer exists', async () => {
    setStoreTeams([]);
    render(wrap(null));
    act(() => actions.openTeamModal(pinnedReference(pinnedState)));
    const modal = await screen.findByTestId('team-pinned-detail');
    const button = within(modal).getByTestId(
      'pinned-view-current',
    ) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(button.textContent).toMatch(/Current team unavailable/);
  });

  it('live mode still substitutes the freshest store team', async () => {
    render(wrap(null));
    act(() => actions.openTeamModal(liveTeam({ name: 'Snapshot Name' })));
    const modal = await screen.findByTestId('team-modal');
    expect(within(modal).getByText('Renamed Today')).toBeTruthy();
    act(() => setStoreTeams([liveTeam({ name: 'Fresher Name' })]));
    expect(within(modal).getByText('Fresher Name')).toBeTruthy();
  });
});

describe('TeamTable pinned mode', () => {
  it('keeps compact recorded roster names intact instead of shortening them to six characters', () => {
    render(wrap(<TeamTable pinned={toDisplayTeam(pinnedState)} compact />));
    const name = within(screen.getByTestId('pinned-table-row-2')).getByText(
      'north_captain',
    );
    expect(name.className).not.toMatch(/hidden|truncate/);
    expect(screen.queryByText('north_...')).toBeNull();
  });
  const rows = () =>
    screen.getAllByTestId(/^pinned-table-row-/).map((r) => r.textContent);

  it('rerenders when the state changes but the members do not', () => {
    const view = render(
      wrap(<TeamTable pinned={toDisplayTeam(pinnedState)} />),
    );
    expect(rows()[0]).toContain('4,000');
    const next = stateWith(
      {
        draft_mmr_by_user_id: { '2': 4100, '3': 3500, '4': 3000, '13': 2000 },
        total_draft_mmr: 12600,
      },
      { id: NEXT_STATE_ID, revision: 8 },
    );
    view.rerender(wrap(<TeamTable pinned={toDisplayTeam(next)} />));
    expect(rows()[0]).toContain('4,100');
  });

  it('rerenders a live team whose captain or ratings changed with equal members', () => {
    const members = [
      user(9, 'new_captain', 6000),
      user(4, 'north_member', 3000),
    ];
    const client = new QueryClient();
    const view = render(
      wrap(<TeamTable team={liveTeam({ members })} />, client),
    );
    expect(screen.getByText('6000')).toBeTruthy();
    view.rerender(
      wrap(
        <TeamTable
          team={liveTeam({
            members: [user(9, 'new_captain', 6100), members[1]],
          })}
        />,
        client,
      ),
    );
    expect(screen.getByText('6100')).toBeTruthy();
  });

  it('sorts rows and strips by frozen ratings without positions', () => {
    render(
      wrap(
        <TeamTable
          pinned={toDisplayTeam(pinnedState)}
          useStrips
          organizationId={7}
        />,
      ),
    );
    const strips = screen.getAllByTestId(/^team-member-/);
    expect(strips.map((s) => s.getAttribute('data-testid'))).toEqual([
      'team-member-2',
      'team-member-3',
      'team-member-4',
      'team-member-13',
    ]);
    expect(
      within(strips[0]).getByTestId('user-strip-org-mmr').textContent,
    ).toContain('4,000');
    expect(screen.queryByTestId('role-positions')).toBeNull();
    expect(within(strips[3]).getByText('Player #13')).toBeTruthy();
  });
});

describe('UserStrip pinned rating', () => {
  it('shows the explicit rating instead of the contextual one and hides league MMR', () => {
    const person = {
      pk: 4,
      username: 'north_member',
      mmr: 9999,
      league_mmr: 8888,
    } as unknown as UserType;
    render(
      wrap(
        <UserStrip
          user={person}
          pinnedRating={3000}
          organizationId={7}
          data-testid="strip"
        />,
      ),
    );
    const strip = screen.getByTestId('strip');
    expect(
      within(strip).getByTestId('user-strip-org-mmr').textContent,
    ).toContain('3,000');
    expect(strip.textContent).not.toContain('9,999');
    expect(strip.textContent).not.toContain('8,888');
  });
});

describe('TeamStateDialog', () => {
  it('loads a recorded state by id and renders it read-only', async () => {
    axiosMock.get.mockImplementation((url: string) =>
      url === `/team-states/${STATE_ID}/`
        ? Promise.resolve({ data: stateBody })
        : Promise.reject(new Error(`unexpected GET ${url}`)),
    );
    render(
      wrap(<TeamStateDialog stateId={STATE_ID} open onOpenChange={() => {}} />),
    );
    const modal = await screen.findByTestId('team-pinned-detail');
    expect(within(modal).getByText('Team North')).toBeTruthy();
    expect(within(modal).queryByTestId('pinned-view-current')).toBeNull();
    expect(teamGets()).toHaveLength(0);
  });

  it('says when the recorded state cannot be read', async () => {
    axiosMock.get.mockRejectedValue(
      Object.assign(new Error('nope'), {
        isAxiosError: true,
        response: { status: 404 },
      }),
    );
    render(
      wrap(<TeamStateDialog stateId={STATE_ID} open onOpenChange={() => {}} />),
    );
    expect(await screen.findByText('Recorded state unavailable.')).toBeTruthy();
  });
});
