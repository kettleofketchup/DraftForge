// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { BracketMatchDTO } from '~/components/bracket/schemas';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import {
  GAME,
  bracketMatch,
  liveNorth,
  liveSouth,
  revId,
  revisionDetail,
  summary,
} from '~/features/game-lineups/__tests__/fixtures';
import { useBracketQuery } from '~/hooks/useBracket';
import { useBracketStore } from '~/store/bracketStore';
import { MatchStatsModal } from '../MatchStatsModal';

const { loadBracket, axiosMock, canManage } = vi.hoisted(() => ({
  loadBracket: vi.fn(),
  axiosMock: { get: vi.fn(), post: vi.fn() },
  canManage: { value: false },
}));

vi.mock('~/components/api/bracketAPI', () => ({
  loadBracket,
  advanceWinner: vi.fn(),
  saveBracket: vi.fn(),
}));
vi.mock('~/components/api/axios', () => ({
  default: axiosMock,
  api: axiosMock,
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock('~/store/userStore', async () => {
  const { create } = await import('zustand');
  const store = create(() => ({
    currentUser: { pk: 6 },
    tournament: { pk: 5, teams: [] },
  }));
  return { useUserStore: store };
});
vi.mock('~/hooks/useCanManageTournament', () => ({
  useCanManageCurrentTournament: () => canManage.value,
}));
vi.mock('~/hooks/useHeroDraft', () => ({
  useCreateHeroDraft: () => ({ isPending: false, mutateAsync: vi.fn() }),
  useResetHeroDraft: () => ({ isPending: false, mutateAsync: vi.fn() }),
}));
vi.mock('~/hooks/useGameLobby', () => ({
  useGameLobby: () => ({ data: undefined }),
}));
vi.mock('~/components/lobby/LobbyPanel', () => ({ LobbyPanel: () => null }));
vi.mock('../DotaMatchStatsModal', () => ({ DotaMatchStatsModal: () => null }));
vi.mock('../LinkSteamMatchModal', () => ({ LinkSteamMatchModal: () => null }));

let lineupVersion = 2;

function dto(): BracketMatchDTO {
  return {
    pk: GAME,
    round: 1,
    position: 0,
    bracket_type: 'winners',
    elimination_type: 'double',
    radiant_team: liveNorth,
    dire_team: liveSouth,
    winning_team: null,
    status: 'pending',
    gameid: null,
    herodraft_id: null,
    lobby_state: null,
    lineup: summary({
      version: lineupVersion,
      active_revision_id: revId(lineupVersion),
    }),
    live_team_ids: { radiant: 1, dire: 2, winning: null },
  } as BracketMatchDTO;
}

function Harness() {
  useBracketQuery(5);
  const match = useBracketStore((s) => s.matches.find((m) => m.id === 'w-1-0'));
  if (!match) return null;
  return <MatchStatsModal match={match} isOpen onClose={() => {}} />;
}

let qc: QueryClient;

function providers(url: string) {
  return ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[url]}>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <SharedPopoverProvider>{children}</SharedPopoverProvider>
        </TooltipProvider>
      </QueryClientProvider>
    </MemoryRouter>
  );
}

function renderAt(url: string) {
  const Providers = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[url]}>
      <QueryClientProvider client={qc}>
        <TooltipProvider>
          <SharedPopoverProvider>{children}</SharedPopoverProvider>
        </TooltipProvider>
      </QueryClientProvider>
    </MemoryRouter>
  );
  return render(<Harness />, { wrapper: Providers });
}

beforeEach(() => {
  vi.clearAllMocks();
  canManage.value = false;
  lineupVersion = 2;
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  useBracketStore.setState({
    matches: [],
    isDirty: false,
    hasStructuralEdits: false,
    pendingResultWrites: 0,
    baseVersion: null,
  });
  loadBracket.mockImplementation(async () => ({
    tournamentId: 5,
    version: `v${lineupVersion}`,
    matches: [dto()],
  }));
  axiosMock.get.mockImplementation(async (url: string) => {
    const match = url.match(/lineup\/revisions\/.*0000000000(\d)\/$/);
    if (match) return { data: revisionDetail(Number(match[1])) };
    throw new Error(`unexpected GET ${url}`);
  });
});

describe('MatchStatsModal pinned lineup', () => {
  it('keeps the series score on a pinned completed game', async () => {
    const match = bracketMatch({
      status: 'completed',
      radiantScore: 2,
      direScore: 1,
    });
    render(<MatchStatsModal match={match} isOpen onClose={() => {}} />, {
      wrapper: providers('/tournament/5/bracket/match/41'),
    });
    expect(
      within(screen.getByTestId('lineup-side-radiant')).getByTestId(
        'lineup-side-score',
      ),
    ).toHaveTextContent('2');
    await waitFor(() =>
      expect(screen.getByTestId('lineup-side-radiant')).toHaveAttribute(
        'data-team-view',
        'pinned',
      ),
    );
    expect(
      within(screen.getByTestId('lineup-side-radiant')).getByTestId(
        'lineup-side-score',
      ),
    ).toHaveTextContent('2');
    expect(
      within(screen.getByTestId('lineup-side-dire')).getByTestId(
        'lineup-side-score',
      ),
    ).toHaveTextContent('1');
  });

  it('hides the earlier-version banner when the active revision is deep-linked', async () => {
    renderAt(`/tournament/5/bracket/match/41?lineup_revision=${revId(2)}`);
    await waitFor(() =>
      expect(screen.getByTestId('lineup-side-radiant')).toHaveAttribute(
        'data-team-view',
        'pinned',
      ),
    );
    expect(screen.queryByTestId('lineup-selected-banner')).toBeNull();
  });

  it('names the selected earlier version, its kind and time', async () => {
    renderAt(`/tournament/5/bracket/match/41?lineup_revision=${revId(1)}`);
    const banner = await screen.findByTestId('lineup-selected-banner');
    await waitFor(() => expect(banner).toHaveTextContent('Viewing lineup v1'));
    expect(banner).toHaveTextContent('Locked by staff');
  });

  it('shows recorded sides while result buttons act on live teams', async () => {
    canManage.value = true;
    renderAt('/tournament/5/bracket/match/41');
    await waitFor(() =>
      expect(screen.getByTestId('lineup-side-radiant')).toHaveAttribute(
        'data-team-view',
        'pinned',
      ),
    );
    const radiant = screen.getByTestId('lineup-side-radiant');
    expect(
      within(radiant).getAllByText(/north_new_captain/).length,
    ).toBeGreaterThan(0);
    expect(within(radiant).getByText('North corrected')).toBeInTheDocument();
    expect(screen.queryByText('North renamed today')).toBeNull();
    expect(screen.getByTestId('radiantWinsButton')).toHaveTextContent(
      'north_today',
    );
    expect(screen.getByTestId('lineup-correct-btn')).toBeInTheDocument();
  });

  it('gives a captain no correction controls', async () => {
    renderAt('/tournament/5/bracket/match/41');
    await screen.findByTestId('lineup-status');
    expect(screen.queryByTestId('lineup-correct-btn')).toBeNull();
    expect(screen.queryByTestId('lineup-lock-btn')).toBeNull();
  });

  it('keeps a deep-linked v1 through a bracket refetch to a newer version', async () => {
    renderAt(`/tournament/5/bracket/match/41?lineup_revision=${revId(1)}`);
    await waitFor(() =>
      expect(
        within(screen.getByTestId('lineup-side-radiant')).getByText(
          'North at lock',
        ),
      ).toBeInTheDocument(),
    );
    lineupVersion = 3;
    await act(async () => {
      await qc.invalidateQueries({ queryKey: ['bracket', 5] });
    });
    await waitFor(() =>
      expect(screen.getByTestId('lineup-status')).toHaveTextContent('v3'),
    );
    expect(
      within(screen.getByTestId('lineup-side-radiant')).getByText(
        'North at lock',
      ),
    ).toBeInTheDocument();
    expect(axiosMock.get).not.toHaveBeenCalledWith(
      expect.stringContaining(revId(3)),
    );
  });
});
