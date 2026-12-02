// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter, useLocation } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useBracketStore } from '~/store/bracketStore';
import { useUserStore } from '~/store/userStore';
import { GameLineupHistory, GameLineupPanel } from '../GameLineupHistory';
import { useLineupRevisionSelection, useLineupView } from '../queries';
import {
  GAME,
  bracketMatch,
  historyPage,
  people,
  person,
  revId,
  revision,
  revisionDetail,
  summary,
} from './fixtures';

const axiosMock = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('~/components/api/axios', () => ({
  default: axiosMock,
  api: axiosMock,
}));

function wrapper(initial = '/tournament/5/bracket/match/41?tab=bracket') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const Wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter initialEntries={[initial]}>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </MemoryRouter>
  );
  return { Wrapper, client };
}

beforeEach(() => {
  axiosMock.get.mockReset();
  axiosMock.post.mockReset();
});

describe('GameLineupHistory', () => {
  function routePages() {
    axiosMock.get.mockImplementation(
      async (url: string, config?: { params?: Record<string, unknown> }) => {
        expect(url).toBe(`/game/${GAME}/lineup/history/`);
        if (config?.params?.cursor === 'older') {
          return { data: historyPage([revision(1)]) };
        }
        return {
          data: historyPage(
            [revision(2, { actor_id: 4, reason: 'Wrong side recorded' })],
            {
              next_cursor: 'older',
              people: { ...people, '4': person(4, 'staff_corrector') },
            },
          ),
        };
      },
    );
  }

  it('pages through versions and selects an older one explicitly', async () => {
    routePages();
    const onSelect = vi.fn();
    const { Wrapper } = wrapper();
    render(
      <GameLineupHistory
        gameId={GAME}
        selectedRevisionId={null}
        onSelect={onSelect}
      />,
      { wrapper: Wrapper },
    );
    const active = await screen.findByTestId(`lineup-version-${revId(2)}`);
    expect(active).toHaveTextContent('v2');
    expect(active).toHaveTextContent('Active');
    expect(screen.getByText(/Wrong side recorded/)).toBeInTheDocument();
    expect(screen.getByTestId('lineup-version-actor')).toHaveTextContent(
      'staff_corrector',
    );

    fireEvent.click(screen.getByTestId('lineup-history-older'));
    const old = await screen.findByTestId(`lineup-version-${revId(1)}`);
    expect(screen.queryByTestId(`lineup-version-${revId(2)}`)).toBeNull();
    fireEvent.click(old);
    expect(onSelect).toHaveBeenCalledWith(revId(1));

    fireEvent.click(screen.getByTestId('lineup-history-newer'));
    expect(
      await screen.findByTestId(`lineup-version-${revId(2)}`),
    ).toBeInTheDocument();
  });

  it('shows no reason to a public viewer', async () => {
    axiosMock.get.mockResolvedValue({
      data: historyPage([revision(2), revision(1)]),
    });
    const { Wrapper } = wrapper();
    render(
      <GameLineupHistory
        gameId={GAME}
        selectedRevisionId={revId(1)}
        onSelect={vi.fn()}
      />,
      { wrapper: Wrapper },
    );
    await screen.findByTestId(`lineup-version-${revId(1)}`);
    expect(screen.queryByText(/Reason/)).toBeNull();
    expect(screen.queryByTestId('lineup-version-actor')).toBeNull();
    expect(screen.getByTestId(`lineup-version-${revId(1)}`)).toHaveAttribute(
      'aria-current',
      'true',
    );
  });

  it('does not reuse a staff history after the viewer changes', async () => {
    const originalUser = useUserStore.getState().currentUser;
    try {
      act(() => {
        useUserStore.setState({ currentUser: person(4, 'staff') as never });
      });
      axiosMock.get.mockResolvedValueOnce({
        data: historyPage([revision(2, { actor_id: 4, reason: 'Staff note' })]),
      });
      const { Wrapper } = wrapper();
      const view = render(
        <GameLineupHistory
          gameId={GAME}
          selectedRevisionId={null}
          onSelect={vi.fn()}
        />,
        { wrapper: Wrapper },
      );
      expect(await screen.findByText(/Staff note/)).toBeInTheDocument();

      axiosMock.get.mockResolvedValueOnce({
        data: historyPage([revision(2)]),
      });
      act(() => {
        useUserStore.setState({ currentUser: {} as never });
      });
      view.rerender(
        <GameLineupHistory
          gameId={GAME}
          selectedRevisionId={null}
          onSelect={vi.fn()}
        />,
      );
      await waitFor(() => expect(axiosMock.get).toHaveBeenCalledTimes(2));
      await waitFor(() => expect(screen.queryByText(/Staff note/)).toBeNull());
    } finally {
      useUserStore.setState({ currentUser: originalUser });
    }
  });

  it('explains a history the viewer cannot read', async () => {
    axiosMock.get.mockRejectedValue(
      Object.assign(new Error('nf'), {
        isAxiosError: true,
        response: { status: 404 },
      }),
    );
    const { Wrapper } = wrapper();
    render(
      <GameLineupHistory
        gameId={GAME}
        selectedRevisionId={null}
        onSelect={vi.fn()}
      />,
      { wrapper: Wrapper },
    );
    expect(
      await screen.findByText(/Lineup history is not available/),
    ).toBeInTheDocument();
  });
});

describe('useLineupView', () => {
  it('resolves v1 with a fresh GET while v2 is active', async () => {
    axiosMock.get.mockImplementation(async (url: string) => {
      expect(url).toBe(`/game/${GAME}/lineup/revisions/${revId(1)}/`);
      return { data: revisionDetail(1) };
    });
    const { Wrapper } = wrapper();
    const { result } = renderHook(
      () => useLineupView(bracketMatch(), revId(1)),
      { wrapper: Wrapper },
    );
    await waitFor(() => expect(result.current.mode).toBe('pinned'));
    const view = result.current;
    if (view.mode !== 'pinned') return;
    expect(view.revision.version).toBe(1);
    expect(view.radiant?.payload.name).toBe('North at lock');
  });

  it('shows unavailable, not the current lineup, for a deleted revision', async () => {
    axiosMock.get.mockRejectedValue(
      Object.assign(new Error('nf'), {
        isAxiosError: true,
        response: { status: 404 },
      }),
    );
    const { Wrapper } = wrapper();
    const { result } = renderHook(
      () => useLineupView(bracketMatch(), revId(1)),
      { wrapper: Wrapper },
    );
    await waitFor(() => expect(result.current.mode).toBe('unavailable'));
  });
});

describe('useLineupRevisionSelection', () => {
  it('keeps the selection in the URL across re-renders', () => {
    const { Wrapper } = wrapper();
    const { result, rerender } = renderHook(
      () => ({
        selection: useLineupRevisionSelection(false, GAME),
        location: useLocation(),
      }),
      { wrapper: Wrapper },
    );
    act(() => result.current.selection.select(revId(1)));
    rerender();
    expect(result.current.selection.selectedRevisionId).toBe(revId(1));
    expect(result.current.location.search).toContain('tab=bracket');
    expect(result.current.location.search).toContain(
      `lineup_revision=${revId(1)}`,
    );
    act(() => result.current.selection.select(null));
    expect(result.current.location.search).toBe('?tab=bracket');
  });

  it('reads a deep link', () => {
    const { Wrapper } = wrapper(`/x?lineup_revision=${revId(1)}`);
    const { result } = renderHook(
      () => useLineupRevisionSelection(false, GAME),
      { wrapper: Wrapper },
    );
    expect(result.current.selectedRevisionId).toBe(revId(1));
  });

  it('uses local state when embedded and resets for another game', () => {
    const { Wrapper } = wrapper(`/x?lineup_revision=${revId(1)}`);
    const { result, rerender } = renderHook(
      ({ game }) => useLineupRevisionSelection(true, game),
      { wrapper: Wrapper, initialProps: { game: GAME } },
    );
    expect(result.current.selectedRevisionId).toBeNull();
    act(() => result.current.select(revId(2)));
    expect(result.current.selectedRevisionId).toBe(revId(2));
    rerender({ game: GAME + 1 });
    expect(result.current.selectedRevisionId).toBeNull();
  });
});

describe('GameLineupPanel', () => {
  const panel = (
    props: Partial<Parameters<typeof GameLineupPanel>[0]> = {},
  ) => {
    const { Wrapper } = wrapper();
    axiosMock.get.mockResolvedValue({ data: historyPage([revision(2)]) });
    return render(
      <GameLineupPanel
        match={bracketMatch()}
        canManage={false}
        selectedRevisionId={null}
        onSelect={vi.fn()}
        teams={[]}
        {...props}
      />,
      { wrapper: Wrapper },
    );
  };

  it('gives viewers and captains no lock or correction controls', () => {
    panel();
    expect(screen.getByTestId('lineup-status')).toHaveTextContent('v2');
    expect(screen.queryByTestId('lineup-lock-btn')).toBeNull();
    expect(screen.queryByTestId('lineup-correct-btn')).toBeNull();
  });

  it('offers staff a correction on a locked game', () => {
    panel({ canManage: true });
    expect(screen.getByTestId('lineup-correct-btn')).toBeInTheDocument();
    expect(screen.queryByTestId('lineup-lock-btn')).toBeNull();
  });

  it('offers staff a lock on a complete preview', async () => {
    const onSelect = vi.fn();
    panel({
      canManage: true,
      onSelect,
      match: bracketMatch({
        lineup: summary({
          status: 'live_preview',
          version: 0,
          available: false,
          active_revision_id: null,
          radiant: null,
          dire: null,
        }) as never,
      }),
    });
    axiosMock.post.mockResolvedValue({
      data: { lineup: revision(1), game: undefined },
    });
    fireEvent.click(screen.getByTestId('lineup-lock-btn'));
    await waitFor(() =>
      expect(axiosMock.post).toHaveBeenCalledWith(
        `/game/${GAME}/lineup/lock/`,
        { expected_version: 0 },
      ),
    );
  });

  it('offers no correction for a bye or a game awaiting teams', () => {
    const { unmount } = panel({
      canManage: true,
      match: bracketMatch({
        direTeam: undefined,
        liveTeamIds: { radiant: 1, dire: null, winning: null },
        lineup: summary({
          status: 'no_complete_lineup',
          available: false,
          active_revision_id: null,
        }) as never,
      }),
    });
    expect(screen.queryByTestId('lineup-correct-btn')).toBeNull();
    unmount();
    panel({
      canManage: true,
      match: bracketMatch({
        direTeam: undefined,
        liveTeamIds: { radiant: 1, dire: null, winning: null },
        lineup: summary({
          status: 'live_preview',
          version: 0,
          available: false,
          active_revision_id: null,
          radiant: null,
          dire: null,
        }) as never,
      }),
    });
    expect(screen.getByTestId('lineup-status')).toHaveAttribute(
      'data-lineup-status',
      'awaiting_teams',
    );
    expect(screen.queryByTestId('lineup-correct-btn')).toBeNull();
    expect(screen.queryByTestId('lineup-lock-btn')).toBeNull();
  });

  it('holds the lock while the bracket has unsaved edits', () => {
    useBracketStore.setState({ isDirty: true });
    try {
      panel({
        canManage: true,
        match: bracketMatch({
          lineup: summary({
            status: 'live_preview',
            version: 0,
            available: false,
            active_revision_id: null,
            radiant: null,
            dire: null,
          }) as never,
        }),
      });
      expect(screen.getByTestId('lineup-lock-btn')).toBeDisabled();
    } finally {
      useBracketStore.setState({ isDirty: false });
    }
  });

  it('holds the correction while the bracket has unsaved edits', () => {
    useBracketStore.setState({ isDirty: true });
    try {
      panel({ canManage: true });
      expect(screen.getByTestId('lineup-correct-btn')).toBeDisabled();
    } finally {
      useBracketStore.setState({ isDirty: false });
    }
  });

  it('describes the unknown lineup without pointing at the cards', () => {
    panel({
      match: bracketMatch({
        lineup: summary({
          status: 'unknown_pre_rollout',
          available: false,
          active_revision_id: null,
        }) as never,
      }),
    });
    expect(
      screen.getByText('Teams shown are current, not as played.'),
    ).toBeInTheDocument();
  });

  it('hides controls in the embedded bracket', () => {
    panel({ canManage: true, embedded: true });
    expect(screen.queryByTestId('lineup-correct-btn')).toBeNull();
  });

  it('returns to the active lineup from a historical selection', () => {
    const onSelect = vi.fn();
    panel({ selectedRevisionId: revId(1), onSelect });
    fireEvent.click(screen.getByTestId('lineup-return-active'));
    expect(onSelect).toHaveBeenCalledWith(null);
  });

  it('labels a bye distinctly from an unknown lineup', () => {
    const { unmount } = panel({
      match: bracketMatch({
        direTeam: undefined,
        lineup: summary({
          status: 'no_complete_lineup',
          available: false,
          active_revision_id: null,
        }) as never,
      }),
    });
    const bye = screen.getByTestId('lineup-status').textContent;
    unmount();
    panel({
      match: bracketMatch({
        lineup: summary({
          status: 'unknown_pre_rollout',
          available: false,
          active_revision_id: null,
        }) as never,
      }),
    });
    expect(screen.getByTestId('lineup-status').textContent).not.toBe(bye);
    expect(screen.getByTestId('lineup-status')).toHaveAttribute(
      'data-lineup-status',
      'unknown',
    );
  });
});
