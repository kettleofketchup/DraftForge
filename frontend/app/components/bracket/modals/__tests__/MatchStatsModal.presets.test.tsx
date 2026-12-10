// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { toast } from 'sonner';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { configStatusMessage } from '~/components/herodraft/configuration/statusMessages';
import type { BracketMatch } from '../../types';
import { MatchStatsModal } from '../MatchStatsModal';

const createDraft = vi.fn();

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}));
vi.mock('~/store/userStore', async () => {
  const { create } = await import('zustand');
  return {
    useUserStore: create(() => ({
      currentUser: { pk: 1 },
      tournament: { pk: 7 },
    })),
  };
});
vi.mock('~/store/bracketStore', async () => {
  const { create } = await import('zustand');
  return {
    useBracketStore: create(() => ({
      matches: [],
      isDirty: false,
      hasStructuralEdits: false,
      setMatchWinner: () => {},
      advanceWinner: () => {},
      unsetMatchWinner: () => {},
      holdResultForSave: () => {},
    })),
  };
});
vi.mock('~/hooks/useCanManageTournament', () => ({
  useCanManageCurrentTournament: () => true,
}));
vi.mock('~/hooks/useHeroDraft', () => ({
  useCreateHeroDraft: () => ({ isPending: false, mutateAsync: createDraft }),
  useResetHeroDraft: () => ({ isPending: false, mutateAsync: vi.fn() }),
}));
vi.mock('~/hooks/useBracket', () => ({
  MATCH_RESULT_MUTATION_KEY: ['bracket-match-result'],
  usePersistMatchResult: () => ({ isPending: false, mutate: vi.fn() }),
}));
vi.mock('~/hooks/useGameLobby', () => ({
  useGameLobby: () => ({ data: undefined }),
}));
vi.mock('~/components/lobby/LobbyPanel', () => ({ LobbyPanel: () => null }));
vi.mock('../DotaMatchStatsModal', () => ({ DotaMatchStatsModal: () => null }));
vi.mock('../LinkSteamMatchModal', () => ({ LinkSteamMatchModal: () => null }));

const team = (pk: number, name: string) =>
  ({
    pk,
    name,
    captain: { pk: pk * 10, username: name },
  }) as unknown as BracketMatch['radiantTeam'];

const match: BracketMatch = {
  id: 'w-1-0',
  gameId: 42,
  round: 1,
  position: 0,
  bracketType: 'winners',
  eliminationType: 'double',
  radiantTeam: team(1, 'Ember Lynx'),
  direTeam: team(2, 'Cinder'),
  status: 'pending',
};

function Wrapper({ children }: { children: ReactNode }) {
  return (
    <MemoryRouter initialEntries={['/tournament/7']}>
      <QueryClientProvider client={new QueryClient()}>
        <Routes>
          <Route path="/tournament/:pk" element={children} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>
  );
}

beforeEach(() => {
  createDraft.mockReset();
  vi.mocked(toast.error).mockReset();
});

describe('MatchStatsModal Start Draft configuration errors', () => {
  it('toasts the deadlock_preset_required message', async () => {
    createDraft.mockRejectedValue({
      response: {
        status: 400,
        data: {
          code: 'deadlock_preset_required',
          detail: 'Choose a Deadlock hero-draft preset before drafting.',
        },
      },
    });
    render(
      <MatchStatsModal
        match={match}
        isOpen
        onClose={() => {}}
        onOpenHeroDraft={vi.fn()}
      />,
      { wrapper: Wrapper },
    );
    fireEvent.click(screen.getByTestId('view-draft-btn'));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        configStatusMessage('deadlock_preset_required'),
      ),
    );
    expect(configStatusMessage('deadlock_preset_required')).toBe(
      'Choose a Deadlock hero-draft preset in the event or tournament settings',
    );
  });

  it('keeps the generic message for other failures', async () => {
    createDraft.mockRejectedValue(new Error('Network Error'));
    render(
      <MatchStatsModal
        match={match}
        isOpen
        onClose={() => {}}
        onOpenHeroDraft={vi.fn()}
      />,
      { wrapper: Wrapper },
    );
    fireEvent.click(screen.getByTestId('view-draft-btn'));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'Failed to create draft: Network Error',
      ),
    );
  });
});
