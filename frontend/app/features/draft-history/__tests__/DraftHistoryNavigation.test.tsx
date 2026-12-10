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
import type { ReactNode } from 'react';
import { MemoryRouter, useSearchParams } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  CurrentTeamSection,
  PickOrderSection,
} from '~/components/teamdraft/sections';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import { DraftHistoryNavigation } from '../DraftHistoryNavigation';
import { draftHistoryKeys, draftHistoryPageOptions } from '../queries';
import type { DraftCheckpoint } from '../schemas';
import {
  OLD_RUN_ID,
  RUN_ID,
  checkpoint,
  cpId,
  detail,
  page,
  run,
} from './fixtures';

const axiosMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('~/components/api/axios', () => ({ default: axiosMock }));
vi.mock('~/components/user/positions', () => ({
  RolePositions: () => <span />,
}));
vi.mock('~/components/player/PlayerModal', () => ({ PlayerModal: () => null }));
vi.mock('~/components/teamdraft/TeamPositionCoverage', () => ({
  TeamPositionCoverageRow: () => <span />,
}));

const TOURNAMENT = 5;
const DRAFT = 9;

const first = checkpoint(1, {
  kind: 'initialized',
  round_id: null,
  pick_number: null,
  picker_id: null,
  drafting_team_id: null,
  choice_id: null,
});
const picked = checkpoint(2);
const undone = checkpoint(3, {
  kind: 'pick_undone',
  choice_id: null,
  superseded_checkpoint_id: picked.id,
});
const repick = checkpoint(4, {
  choice_id: 30,
  superseded_checkpoint_id: picked.id,
});
const activeCheckpoints = [first, picked, undone, repick];
const oldRunCheckpoints = [
  checkpoint(1, { id: cpId(101), run_id: OLD_RUN_ID, kind: 'initialized' }),
  checkpoint(2, { id: cpId(102), run_id: OLD_RUN_ID }),
];

function routeHistory(
  options: { delayDetail?: Promise<void>; active?: DraftCheckpoint[] } = {},
) {
  const active = options.active ?? activeCheckpoints;
  axiosMock.get.mockImplementation(
    async (url: string, config?: { params?: Record<string, unknown> }) => {
      const history = url.match(/^\/draft\/(\d+)\/history\/$/);
      if (history) {
        const runId = config?.params?.run ?? RUN_ID;
        return {
          data:
            runId === OLD_RUN_ID
              ? page(oldRunCheckpoints, OLD_RUN_ID)
              : page(active),
        };
      }
      const detailMatch = url.match(/^\/draft\/(\d+)\/checkpoints\/(.+)\/$/);
      if (detailMatch) {
        await options.delayDetail;
        const cp = [...activeCheckpoints, ...oldRunCheckpoints].find(
          (c) => c.id === detailMatch[2],
        );
        if (!cp) throw Object.assign(new Error('nf'), { isAxiosError: true });
        return { data: detail(cp) };
      }
      throw new Error(`unexpected ${url}`);
    },
  );
}

function setLive(tournamentId = TOURNAMENT, latestSequence = 4) {
  const draft = {
    pk: DRAFT,
    draft_style: 'snake',
    latest_round: 104,
    draft_rounds: [
      { pk: 102, pick_number: 2, committed_checkpoint_id: cpId(4) },
      { pk: 104, pick_number: 4, choice: null },
    ],
    history: { active_run_id: RUN_ID, latest_sequence: latestSequence },
  };
  useUserStore.setState({
    tournament: { pk: tournamentId, teams: [], draft } as never,
    draft: draft as never,
    curDraftRound: draft.draft_rounds[1] as never,
  });
}

let client: QueryClient;

const seenSearches: string[] = [];

function SearchProbe() {
  const [params] = useSearchParams();
  seenSearches.push(params.toString());
  return <span data-testid="search">{params.toString()}</span>;
}

function renderNav(
  initialUrl = '/tournament/5/teams/draft',
  extra?: ReactNode,
) {
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialUrl]}>
        <TooltipProvider>
          <SharedPopoverProvider>
            <DraftHistoryNavigation />
            <SearchProbe />
            {extra}
          </SharedPopoverProvider>
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const optionLabels = () =>
  within(screen.getByTestId('draft-history-checkpoint'))
    .getAllByRole('option')
    .map((o) => o.textContent);

describe('DraftHistoryNavigation', () => {
  beforeEach(() => {
    axiosMock.get.mockReset();
    seenSearches.length = 0;
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    useTournamentStore.setState({ draftHistory: null, autoAdvance: true });
    setLive();
    routeHistory();
  });

  it('enters history at the latest checkpoint and deep-links it', async () => {
    renderNav();
    fireEvent.click(screen.getByTestId('browse-draft-history'));
    await screen.findByTestId('draft-history-navigation');
    await waitFor(() =>
      expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
        'Pick 2 — after pick (re-pick)',
      ),
    );
    expect(useTournamentStore.getState().autoAdvance).toBe(false);
    await waitFor(() =>
      expect(screen.getByTestId('search')).toHaveTextContent(
        `checkpoint=${cpId(4)}`,
      ),
    );
    await waitFor(() =>
      expect(screen.getByTestId('search')).toHaveTextContent(
        `history_run=${RUN_ID}`,
      ),
    );
  });

  it('steps through checkpoints and lists undo and re-pick as distinct attempts', async () => {
    renderNav(`/x?history_run=${RUN_ID}&checkpoint=${cpId(4)}`);
    await screen.findByTestId('draft-history-current');
    await waitFor(() => expect(optionLabels()).toHaveLength(4));
    expect(optionLabels()).toEqual([
      '#1 · Draft started',
      '#2 · Pick 2 — after pick · superseded',
      '#3 · Pick 2 — undone',
      '#4 · Pick 2 — after pick (re-pick)',
    ]);
    expect(screen.getByTestId('draft-history-next')).toBeDisabled();
    fireEvent.click(screen.getByTestId('draft-history-prev'));
    await waitFor(() =>
      expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
        'Pick 2 — undone',
      ),
    );
    fireEvent.keyDown(screen.getByTestId('draft-history-navigation'), {
      key: 'ArrowLeft',
    });
    await waitFor(() =>
      expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
        'Pick 2 — after pick · superseded',
      ),
    );
  });

  it('switches to a retained earlier run after a restart', async () => {
    renderNav(`/x?history_run=${RUN_ID}&checkpoint=${cpId(4)}`);
    const runSelect = await screen.findByTestId('draft-history-run');
    fireEvent.change(runSelect, { target: { value: OLD_RUN_ID } });
    await waitFor(() =>
      expect(useTournamentStore.getState().draftHistory).toMatchObject({
        runId: OLD_RUN_ID,
        selection: { mode: 'pinned', checkpointId: cpId(102) },
      }),
    );
    await waitFor(() =>
      expect(screen.getByTestId('search')).toHaveTextContent(
        `history_run=${OLD_RUN_ID}`,
      ),
    );
  });

  it('resolves a reloaded deep link from the immutable checkpoint, not the live pointer', async () => {
    renderNav(
      `/x?history_run=${RUN_ID}&checkpoint=${picked.id}`,
      <CurrentTeamSection />,
    );
    await waitFor(() =>
      expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
        'Pick 2 — after pick · superseded',
      ),
    );
    expect(axiosMock.get).toHaveBeenCalledWith(
      `/draft/${DRAFT}/checkpoints/${picked.id}/`,
    );
    expect(screen.getByTestId('pinned-current-team')).toHaveTextContent(
      'Team South',
    );
  });

  it('keeps a deep link in the URL while its checkpoint is being selected', async () => {
    renderNav(`/x?history_run=${RUN_ID}&checkpoint=${picked.id}`);
    await waitFor(() =>
      expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
        'Pick 2 — after pick · superseded',
      ),
    );
    expect(seenSearches.length).toBeGreaterThan(0);
    for (const search of seenSearches) {
      expect(search).toContain(`checkpoint=${picked.id}`);
      expect(search).toContain(`history_run=${RUN_ID}`);
    }
  });

  it('returns to live and clears the deep link', async () => {
    renderNav(`/x?history_run=${RUN_ID}&checkpoint=${cpId(4)}`);
    fireEvent.click(await screen.findByTestId('draft-history-return-live'));
    expect(useTournamentStore.getState().draftHistory).toBeNull();
    expect(useTournamentStore.getState().autoAdvance).toBe(true);
    await waitFor(() =>
      expect(screen.getByTestId('search')).toHaveTextContent(/^$/),
    );
    expect(screen.getByTestId('browse-draft-history')).toBeInTheDocument();
  });

  it('refreshes history lists on live sequence changes without moving the selection', async () => {
    renderNav(`/x?history_run=${RUN_ID}&checkpoint=${picked.id}`);
    await screen.findByTestId('draft-history-current');
    const pinBefore = useTournamentStore.getState().draftHistory;
    const invalidate = vi.spyOn(client, 'invalidateQueries');
    act(() => setLive(TOURNAMENT, 7));
    await waitFor(() =>
      expect(invalidate).toHaveBeenCalledWith({
        queryKey: draftHistoryKeys.draft(DRAFT),
      }),
    );
    expect(useTournamentStore.getState().draftHistory).toBe(pinBefore);
    expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
      'Pick 2 — after pick · superseded',
    );
  });

  it('ignores a late checkpoint response after switching tournaments', async () => {
    let release!: () => void;
    routeHistory({ delayDetail: new Promise((r) => (release = r)) });
    renderNav(
      `/x?history_run=${RUN_ID}&checkpoint=${picked.id}`,
      <CurrentTeamSection />,
    );
    await waitFor(() =>
      expect(useTournamentStore.getState().draftHistory).not.toBeNull(),
    );
    act(() => setLive(77));
    await act(async () => {
      release();
    });
    expect(screen.queryByTestId('pinned-current-team')).toBeNull();
    expect(screen.queryByTestId('draft-history-navigation')).toBeNull();
  });

  it('labels run origins for navigation', async () => {
    axiosMock.get.mockImplementation(async (url: string) =>
      url.includes('/history/')
        ? {
            data: page(activeCheckpoints, RUN_ID, [
              run(RUN_ID, true, 4),
              { ...run(OLD_RUN_ID, false, 2), origin: 'resumed_at_rollout' },
            ]),
          }
        : { data: detail(repick) },
    );
    renderNav(`/x?history_run=${RUN_ID}&checkpoint=${cpId(4)}`);
    const runSelect = await screen.findByTestId('draft-history-run');
    const labels = within(runSelect)
      .getAllByRole('option')
      .map((o) => o.textContent);
    expect(labels[0]).toMatch(/\(current\)$/);
    expect(labels[1]).toMatch(/\(resumed at rollout\)$/);
  });

  it('never moves curDraftRound when choosing a checkpoint', async () => {
    const liveRound = useUserStore.getState().curDraftRound;
    renderNav();
    fireEvent.click(screen.getByTestId('browse-draft-history'));
    await waitFor(() =>
      expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
        'Pick 2 — after pick (re-pick)',
      ),
    );
    fireEvent.click(screen.getByTestId('draft-history-prev'));
    await waitFor(() =>
      expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
        'Pick 2 — undone',
      ),
    );
    expect(useUserStore.getState().curDraftRound).toBe(liveRound);
  });

  it('keeps curDraftRound on the live round when the modal closes while pinned', async () => {
    const liveRound = useUserStore.getState().curDraftRound;
    renderNav(`/x?history_run=${RUN_ID}&checkpoint=${picked.id}`);
    await screen.findByTestId('draft-history-current');
    act(() => useTournamentStore.getState().clearDraftHistory());
    expect(useTournamentStore.getState().draftHistory).toBeNull();
    expect(useUserStore.getState().curDraftRound).toBe(liveRound);
  });

  describe('unavailable pick', () => {
    const selectUnavailable = () =>
      useTournamentStore.getState().selectDraftHistory({
        tournamentId: TOURNAMENT,
        draftId: DRAFT,
        runId: RUN_ID,
        pickNumber: 1,
        selection: { mode: 'unavailable', reason: 'unavailable_pre_capture' },
      });

    it('shows the notice once with a path to the first recorded pick', async () => {
      const liveRound = useUserStore.getState().curDraftRound;
      selectUnavailable();
      renderNav(
        '/tournament/5/teams/draft',
        <>
          <CurrentTeamSection />
          <PickOrderSection />
        </>,
      );
      expect(screen.getAllByTestId('history-unavailable')).toHaveLength(1);
      expect(
        screen.getByText('Pick 1 · Historical team state unavailable'),
      ).toBeInTheDocument();
      expect(screen.queryByText('View current teams')).toBeNull();
      fireEvent.click(
        await screen.findByRole('button', { name: 'View first recorded pick' }),
      );
      await waitFor(() =>
        expect(useTournamentStore.getState().draftHistory).toMatchObject({
          runId: RUN_ID,
          selection: { mode: 'pinned', checkpointId: picked.id },
        }),
      );
      await waitFor(() =>
        expect(screen.getByTestId('draft-history-current')).toHaveTextContent(
          'Pick 2 — after pick · superseded',
        ),
      );
      expect(screen.queryByTestId('history-unavailable')).toBeNull();
      expect(useUserStore.getState().curDraftRound).toBe(liveRound);
    });

    it('falls back to the initialized checkpoint when no pick is recorded', async () => {
      routeHistory({ active: [first] });
      selectUnavailable();
      renderNav();
      fireEvent.click(
        await screen.findByRole('button', { name: 'View first recorded pick' }),
      );
      await waitFor(() =>
        expect(useTournamentStore.getState().draftHistory).toMatchObject({
          selection: { mode: 'pinned', checkpointId: first.id },
        }),
      );
    });

    it('omits the button when the run has no checkpoint', async () => {
      routeHistory({ active: [] });
      selectUnavailable();
      renderNav();
      await waitFor(() =>
        expect(
          client.getQueryState(
            draftHistoryPageOptions(DRAFT, RUN_ID, 0).queryKey,
          )?.status,
        ).toBe('success'),
      );
      expect(screen.getByTestId('history-unavailable')).toBeInTheDocument();
      expect(
        screen.queryByRole('button', { name: 'View first recorded pick' }),
      ).toBeNull();
    });
  });
});
