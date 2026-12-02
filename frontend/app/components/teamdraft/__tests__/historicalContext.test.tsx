// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TeamType } from '~/components/tournament/types';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import {
  NORTH_STATE,
  RUN_ID,
  SOUTH_STATE,
  checkpoint,
  cpId,
  detail,
  legacyCheckpoint,
  pageCheckpoint,
} from '~/features/draft-history/__tests__/fixtures';
import { draftHistoryKeys } from '~/features/draft-history/queries';
import type { DetailCheckpoint } from '~/features/draft-history/schemas';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import { CompletedTeamDraftView } from '../CompletedTeamDraftView';
import { DraftRoundView } from '../draftRoundView';
import {
  AvailablePlayersSection,
  CurrentTeamSection,
  PickOrderSection,
} from '../sections';
import { DoublePickThreshold } from '../shuffle/DoublePickThreshold';
import { user } from './fixtures';

vi.mock('~/components/user/positions', () => ({
  RolePositions: () => <span data-testid="role-positions" />,
}));
vi.mock('~/components/player/PlayerModal', () => ({ PlayerModal: () => null }));
vi.mock('../TeamPositionCoverage', () => ({
  TeamPositionCoverageRow: () => <span data-testid="position-coverage" />,
}));
vi.mock('../timer/PickOrderReserve', () => ({
  LivePickOrderReserve: () => <span data-testid="live-reserve" />,
}));
vi.mock('../roundView/TurnIndicator', () => ({
  TurnIndicator: () => <span data-testid="turn-indicator" />,
}));
vi.mock('~/features/league-stats/queries', () => ({
  useLeaguePlayerSummaries: () => ({ data: undefined }),
}));

const TOURNAMENT = 5;
const DRAFT = 9;

// Today's live data: South was renamed, its captain rewritten and roster changed.
const liveTeams = [
  {
    pk: 1,
    name: 'North Today',
    captain: { ...user(2), mmr: 9999 },
    members: [{ ...user(2), mmr: 9999 }, user(40)],
  },
  {
    pk: 2,
    name: 'South Renamed',
    captain: { ...user(99), mmr: 1 },
    members: [{ ...user(99), mmr: 1 }, user(98), user(97)],
  },
] as unknown as TeamType[];

const liveRounds = [
  {
    pk: 101,
    pick_number: 1,
    captain: user(2),
    choice: user(13),
    team: { pk: 1 },
  },
  {
    pk: 102,
    pick_number: 2,
    captain: user(99),
    choice: user(21),
    team: { pk: 2 },
    committed_checkpoint_id: cpId(2),
    history_availability: 'captured',
  },
  {
    pk: 103,
    pick_number: 3,
    captain: user(99),
    choice: user(98),
    team: { pk: 2 },
  },
  { pk: 104, pick_number: 4, captain: user(2), choice: null, team: { pk: 1 } },
];

function setLive(style = 'snake') {
  const draft = {
    pk: DRAFT,
    draft_style: style,
    draft_rounds: liveRounds,
    latest_round: 104,
    users_remaining: [user(30)],
    history: { active_run_id: RUN_ID, latest_sequence: 4 },
  };
  useUserStore.setState({
    tournament: {
      pk: TOURNAMENT,
      teams: liveTeams,
      draft,
      organization_pk: 7,
    } as never,
    draft: draft as never,
    curDraftRound: liveRounds[3] as never,
  });
}

let client: QueryClient;

function pin(cp: DetailCheckpoint = checkpoint(2)) {
  client.setQueryData(draftHistoryKeys.checkpoint(DRAFT, cp.id), detail(cp));
  useTournamentStore.getState().selectDraftHistory({
    tournamentId: TOURNAMENT,
    draftId: DRAFT,
    runId: RUN_ID,
    pickNumber: cp.pick_number,
    selection: { mode: 'pinned', checkpointId: cp.id },
  });
}

function Wrap({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TooltipProvider>
          <SharedPopoverProvider>{children}</SharedPopoverProvider>
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const show = (node: ReactNode) => render(<Wrap>{node}</Wrap>);

describe('historical draft context', () => {
  beforeEach(() => {
    client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
    useTournamentStore.setState({ draftHistory: null });
    setLive();
  });

  afterEach(() => vi.unstubAllGlobals());

  it('shows the live current team when nothing is pinned', () => {
    show(<CurrentTeamSection />);
    expect(screen.getByText("User 2's Team")).toBeInTheDocument();
    expect(screen.queryByTestId('pinned-current-team')).toBeNull();
  });

  it('pins the current team section to the recorded drafting team and original picker', () => {
    pin();
    show(<CurrentTeamSection />);
    const section = screen.getByTestId('pinned-current-team');
    expect(
      within(section).getByRole('heading', { name: 'Team South' }),
    ).toBeInTheDocument();
    expect(
      within(section).getByTestId('recorded-pick-summary'),
    ).toHaveTextContent('south_captain picked south_member for Team South');
    expect(within(section).queryByText(/Picked by/)).toBeNull();
    expect(
      within(section).getByTestId('pinned-table-row-21'),
    ).toBeInTheDocument();
    expect(screen.queryByText('South Renamed')).toBeNull();
    expect(screen.queryByTestId('pinned-table-row-98')).toBeNull();
  });

  it('keeps the pinned selection when live socket data replaces the draft', () => {
    pin();
    show(<CurrentTeamSection />);
    act(() => {
      useUserStore.setState({
        tournament: {
          pk: TOURNAMENT,
          teams: [{ ...liveTeams[1], name: 'Third Name' }],
          draft: {},
        } as never,
        draft: {
          pk: DRAFT,
          draft_rounds: [],
          latest_round: null,
          history: { active_run_id: RUN_ID, latest_sequence: 9 },
        } as never,
        curDraftRound: {} as never,
      });
    });
    expect(screen.getByTestId('pinned-current-team')).toHaveTextContent(
      'Team South',
    );
    expect(useTournamentStore.getState().draftHistory?.selection).toEqual({
      mode: 'pinned',
      checkpointId: cpId(2),
    });
  });

  it('drops the pinned view when another tournament becomes current', () => {
    pin();
    show(<CurrentTeamSection />);
    act(() => {
      useUserStore.setState({
        tournament: { pk: 77, teams: [], draft: {} } as never,
      });
    });
    expect(screen.queryByTestId('pinned-current-team')).toBeNull();
  });

  it('renders recorded snake pick order instead of skipping by today’s choices', () => {
    pin();
    show(<PickOrderSection />);
    const picks = screen.getAllByTestId(/^recorded-pick-/);
    expect(picks.map((p) => p.getAttribute('data-pick-number'))).toEqual([
      '2',
      '3',
      '4',
    ]);
    expect(picks[0]).toHaveTextContent('PICKED');
    expect(picks[0]).toHaveTextContent('5,500');
    expect(screen.queryByTestId('live-reserve')).toBeNull();
  });

  it('renders recorded shuffle order from frozen totals', () => {
    setLive('shuffle');
    pin(checkpoint(2, { draft_style: 'shuffle' }));
    show(<PickOrderSection />);
    const teams = screen.getAllByTestId(/^recorded-order-/);
    expect(teams.map((t) => t.getAttribute('data-state-id'))).toEqual([
      SOUTH_STATE,
      NORTH_STATE,
    ]);
  });

  it('shows the recorded pool instead of live players and keeps projections live-only', () => {
    setLive('shuffle');
    pin();
    show(
      <>
        <AvailablePlayersSection />
        <DoublePickThreshold />
      </>,
    );
    const pool = screen.getByTestId('recorded-pool');
    expect(within(pool).getByTestId('recorded-pool-row-21')).toHaveTextContent(
      'Picked',
    );
    expect(
      within(pool).getByTestId('recorded-pool-row-30'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('available-players-section')).toBeNull();
    expect(screen.queryByText(/Player projections/)).toBeNull();
    expect(
      screen.getByText(
        /Double-pick projections are available in live view only/,
      ),
    ).toBeInTheDocument();
  });

  it('says a legacy checkpoint did not record its pool, without a live fallback', () => {
    pin(legacyCheckpoint(2));
    show(<AvailablePlayersSection />);
    expect(
      screen.getByTestId('recorded-pool-not-recorded'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('available-player')).toBeNull();
  });

  it('shows the pool skeleton for a page-seeded checkpoint, then the players', async () => {
    const cp = checkpoint(2);
    const seeded = { ...detail(cp), checkpoint: pageCheckpoint(cp) };
    client.setQueryData(draftHistoryKeys.checkpoint(DRAFT, cp.id), seeded);
    useTournamentStore.getState().selectDraftHistory({
      tournamentId: TOURNAMENT,
      draftId: DRAFT,
      runId: RUN_ID,
      pickNumber: cp.pick_number,
      selection: { mode: 'pinned', checkpointId: cp.id },
    });
    show(<AvailablePlayersSection />);
    expect(screen.getByTestId('recorded-pool-loading')).toBeInTheDocument();
    expect(screen.queryByRole('table')).toBeNull();
    act(() => {
      client.setQueryData(
        draftHistoryKeys.checkpoint(DRAFT, cp.id),
        detail(cp),
      );
    });
    expect(
      await screen.findByTestId('recorded-pool-row-21'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('recorded-pool-loading')).toBeNull();
  });

  it('renders no pool section while history is unavailable', () => {
    useTournamentStore.getState().selectDraftHistory({
      tournamentId: TOURNAMENT,
      draftId: DRAFT,
      runId: null,
      pickNumber: 1,
      selection: { mode: 'unavailable', reason: 'unavailable_pre_capture' },
    });
    const { container } = show(<AvailablePlayersSection />);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows neither today’s roster nor a repeated notice for a pre-capture pick', () => {
    useTournamentStore.getState().selectDraftHistory({
      tournamentId: TOURNAMENT,
      draftId: DRAFT,
      runId: null,
      pickNumber: 1,
      selection: { mode: 'unavailable', reason: 'unavailable_pre_capture' },
    });
    show(
      <>
        <CurrentTeamSection />
        <PickOrderSection />
      </>,
    );
    // The history navigation owns the single unavailable notice.
    expect(screen.queryByTestId('history-unavailable')).toBeNull();
    expect(screen.queryByText('View current teams')).toBeNull();
    expect(screen.queryByText("User 2's Team")).toBeNull();
    expect(screen.queryByTestId('live-reserve')).toBeNull();
  });

  it('renders no empty top card for a pre-capture pick', () => {
    useTournamentStore.getState().selectDraftHistory({
      tournamentId: TOURNAMENT,
      draftId: DRAFT,
      runId: null,
      pickNumber: 1,
      selection: { mode: 'unavailable', reason: 'unavailable_pre_capture' },
    });
    show(<DraftRoundView />);
    expect(screen.queryByTestId('draft-round-top')).toBeNull();
  });

  it('keeps the top card in the live view', () => {
    show(<DraftRoundView />);
    expect(screen.getByTestId('draft-round-top')).toBeInTheDocument();
  });

  it('pins the whole round view with an all-team grid and hides the turn indicator', () => {
    pin();
    show(<DraftRoundView />);
    expect(screen.queryByTestId('turn-indicator')).toBeNull();
    const grid = screen.getByTestId('pinned-draft-teams');
    expect(within(grid).getByText(/Team North/)).toBeInTheDocument();
    expect(within(grid).getByText(/Team South/)).toBeInTheDocument();
  });

  it('orders the pinned view: summary and pick order, teams, pool, pick log', () => {
    pin();
    show(<DraftRoundView />);
    const order = [
      'recorded-pick-summary',
      'pinned-draft-teams',
      'recorded-pool',
      'recorded-pick-log',
    ].map((id) => screen.getByTestId(id));
    for (let i = 1; i < order.length; i++) {
      expect(
        order[i - 1].compareDocumentPosition(order[i]) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy();
    }
    expect(screen.getAllByTestId('recorded-pick-log')).toHaveLength(1);
  });

  it('renders no pick log in the live view', () => {
    show(<DraftRoundView />);
    expect(screen.queryByTestId('recorded-pick-log')).toBeNull();
  });

  it('labels the pinned drafting team with the shared revision wording', () => {
    pin();
    show(<CurrentTeamSection />);
    const section = screen.getByTestId('pinned-current-team');
    expect(within(section).getByText(/Historical · Revision 3/)).toBeVisible();
    expect(within(section).queryByText(/state 3/)).toBeNull();
  });

  describe('long names in the recorded pick order', () => {
    const LONG = 'Captain '.padEnd(60, 'x');

    function pinLong(cp: DetailCheckpoint) {
      const base = detail(cp);
      const south = base.states[SOUTH_STATE]!;
      client.setQueryData(draftHistoryKeys.checkpoint(DRAFT, cp.id), {
        ...base,
        states: {
          ...base.states,
          [SOUTH_STATE]: {
            ...south,
            payload: { ...south.payload, name: LONG },
          },
        },
        people: {
          ...base.people,
          '20': { ...base.people['20']!, username: LONG },
        },
      });
      useTournamentStore.getState().selectDraftHistory({
        tournamentId: TOURNAMENT,
        draftId: DRAFT,
        runId: RUN_ID,
        pickNumber: cp.pick_number,
        selection: { mode: 'pinned', checkpointId: cp.id },
      });
    }

    const expectFull = (els: HTMLElement[]) => {
      expect(els.length).toBeGreaterThan(0);
      for (const el of els) {
        expect(el).toHaveTextContent(LONG);
        expect(el).toHaveAttribute('title', LONG);
        expect(el.className).not.toMatch(/\btruncate\b/);
      }
    };

    it('shows full captain names in the recorded snake order', () => {
      pinLong(checkpoint(2));
      show(<PickOrderSection />);
      expectFull(screen.getAllByText(LONG));
    });

    it('shows full team names in the recorded shuffle order', () => {
      setLive('shuffle');
      pinLong(checkpoint(2, { draft_style: 'shuffle' }));
      show(<PickOrderSection />);
      expectFull(screen.getAllByText(LONG));
    });

    function setLongLive(style: string) {
      setLive(style);
      const longCaptain = { ...user(2), username: LONG, nickname: LONG };
      const teams = liveTeams.map((t) =>
        t.pk === 1 ? { ...t, captain: longCaptain, members: [longCaptain] } : t,
      );
      const { tournament } = useUserStore.getState();
      useUserStore.setState({ tournament: { ...tournament, teams } as never });
    }

    it.each(['snake', 'shuffle'])(
      'shows full captain names in the live %s order',
      (style) => {
        setLongLive(style);
        show(<PickOrderSection />);
        expectFull(screen.getAllByText(LONG));
      },
    );
  });

  it('labels the completed summary as live', () => {
    show(
      <CompletedTeamDraftView
        teams={liveTeams}
        organizationId={7}
        leaguePk={null}
        rounds={[]}
      />,
    );
    expect(screen.getByText(/Current teams \(live\)/)).toBeInTheDocument();
  });
});
