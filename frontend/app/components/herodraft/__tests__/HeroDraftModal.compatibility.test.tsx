// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import fixture from '../../../../../backend/draft/tests/fixtures/configuration_full_state.json';

const spies = vi.hoisted(() => ({
  grid: vi.fn(),
  panel: vi.fn(),
  completed: vi.fn(),
  history: vi.fn(),
  chat: vi.fn(),
  chatUnmount: vi.fn(),
  confirm: null as null | (() => Promise<void>),
  post: vi.fn(),
  get: vi.fn(),
  toast: Object.assign(
    vi.fn(() => 'draft-toast'),
    {
      success: vi.fn(() => 'draft-success'),
      error: vi.fn(() => 'draft-error'),
      warning: vi.fn(() => 'draft-warning'),
      info: vi.fn(() => 'draft-info'),
      dismiss: vi.fn(),
    },
  ),
}));
vi.mock('sonner', () => ({ toast: spies.toast }));
vi.mock('~/components/api/axios', () => ({
  default: { post: spies.post, get: spies.get },
}));
vi.mock('../HeroGrid', () => ({
  HeroGrid: (props: { onHeroClick: (id: number) => void }) => {
    spies.grid();
    return <button onClick={() => props.onHeroClick(1)}>Select hero</button>;
  },
}));
vi.mock('../DraftPanel', () => ({
  DraftPanel: () => {
    spies.panel();
    return null;
  },
}));
vi.mock('../CompletedDraftView', () => ({
  CompletedDraftView: () => {
    spies.completed();
    return null;
  },
}));
vi.mock('../HeroDraftHistoryModal', () => ({
  HeroDraftHistoryModal: () => {
    spies.history();
    return null;
  },
}));
vi.mock('../chat/HeroDraftChat', async () => {
  const { useEffect } = await import('react');
  return {
    HeroDraftChat: () => {
      spies.chat();
      useEffect(
        () => () => {
          spies.chatUnmount();
        },
        [],
      );
      return <div data-testid="chat" />;
    },
  };
});
vi.mock('~/components/ui/dialogs', () => ({
  ConfirmDialog: (props: { open: boolean; onConfirm: () => Promise<void> }) => {
    if (props.open) spies.confirm = props.onConfirm;
    return props.open ? <div data-testid="confirmation" /> : null;
  },
}));

import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import { HeroDraftPage } from '~/pages/herodraft/HeroDraftPage';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import { useUserStore } from '~/store/userStore';
import { HeroDraftModal } from '../HeroDraftModal';

const original = useHeroDraftStore.getState();
const originalUser = useUserStore.getState();
const store = () => useHeroDraftStore.getState();
const captain = { pk: 1, username: 'captain', nickname: null, avatar: null };
const team = {
  id: 1,
  tournament_team: 1,
  team_name: 'Team',
  captain,
  members: [],
  is_ready: false,
  is_connected: true,
  is_first_pick: true,
  is_radiant: true,
  reserve_time_remaining: 0,
};
const draft = {
  ...fixture,
  state: 'drafting',
  draft_teams: [team],
  current_round: 0,
  rounds: [
    {
      id: 1,
      draft_team: 1,
      round_number: 1,
      action_type: 'pick',
      hero_id: null,
      state: 'active',
      started_at: null,
      completed_at: null,
      grace_time_ms: 0,
      team_name: 'Team',
    },
  ],
};

function tree(id = fixture.id, embedded = false) {
  return (
    <MemoryRouter>
      <TooltipProvider>
        <SharedPopoverProvider>
          <HeroDraftModal
            draftId={id}
            open
            onClose={() => {}}
            embedded={embedded}
            activityHeader={
              embedded ? <div data-testid="activity-header" /> : undefined
            }
          />
        </SharedPopoverProvider>
      </TooltipProvider>
    </MemoryRouter>
  );
}
function accept(raw: unknown = draft, supported = true) {
  act(() => {
    expect(store().acceptDraftState(raw)).toBe(supported);
  });
}
beforeEach(() => {
  vi.clearAllMocks();
  spies.confirm = null;
  useHeroDraftStore.setState({
    ...original,
    connect: vi.fn(),
    reset: vi.fn(),
    startHeartbeat: vi.fn(),
    status: 'connected',
    _currentDraftId: fixture.id,
  });
  useUserStore.setState({ currentUser: captain as never });
});
afterEach(() => {
  useHeroDraftStore.setState(original, true);
  useUserStore.setState(originalUser, true);
});

describe('HeroDraftModal supported-content boundary', () => {
  it.each(['drafting', 'completed'])(
    'never mounts catalog-dependent content for unsupported %s',
    (state) => {
      accept(
        {
          ...draft,
          state,
          draft_config: { ...fixture.draft_config, game_type: 2 },
        },
        false,
      );
      render(tree());
      expect(screen.getByTestId('herodraft-unsupported')).toHaveTextContent(
        'This draft cannot be displayed in this client.',
      );
      for (const spy of [
        spies.grid,
        spies.panel,
        spies.completed,
        spies.history,
        spies.chat,
        spies.toast,
      ])
        expect(spy).not.toHaveBeenCalled();
      expect(screen.queryByText('Anti-Mage')).toBeNull();
      expect(screen.queryByTestId('confirmation')).toBeNull();
    },
  );

  it('shows accessible malformed-state recovery and keeps Activity navigation', () => {
    accept({ ...draft, draft_config: null }, false);
    render(tree(fixture.id, true));
    expect(screen.getByRole('status')).toHaveTextContent(
      'Draft configuration could not be read. Reconnect to request the latest state.',
    );
    expect(screen.getByTestId('activity-header')).toBeTruthy();
    expect(screen.queryByText('Return to bracket')).toBeNull();
    const reconnect = vi.fn();
    act(() => useHeroDraftStore.setState({ reconnect }));
    fireEvent.click(screen.getByTestId('herodraft-unsupported-reconnect'));
    expect(reconnect).toHaveBeenCalledOnce();
  });

  it('checks the requested identity before effects run', () => {
    accept();
    render(tree(fixture.id + 1));
    expect(spies.grid).not.toHaveBeenCalled();
    expect(spies.chat).not.toHaveBeenCalled();
  });

  it('keeps chat mounted on ordinary full-state updates but clears confirmations on revision', () => {
    accept();
    render(tree());
    fireEvent.click(screen.getByText('Select hero'));
    expect(screen.getByTestId('confirmation')).toBeTruthy();
    accept({ ...draft, updated_at: '2026-12-01T01:00:00Z' });
    expect(spies.chatUnmount).not.toHaveBeenCalled();
    accept({ ...draft, configuration_revision: 2 });
    expect(screen.queryByTestId('confirmation')).toBeNull();
    expect(spies.chatUnmount).toHaveBeenCalledOnce();
  });

  it.each(['hero', 'side', 'order'])(
    'refuses a stale %s confirmation after unsupported then supported recovery',
    async (kind) => {
      const choosing = {
        ...draft,
        state: 'choosing',
        roll_winner: { ...team, is_first_pick: null, is_radiant: null },
        draft_teams: [{ ...team, is_first_pick: null, is_radiant: null }],
      };
      const state = kind === 'hero' ? draft : choosing;
      accept(state);
      render(tree());
      fireEvent.click(
        kind === 'hero'
          ? screen.getByText('Select hero')
          : screen.getByTestId(
              kind === 'side'
                ? 'herodraft-choice-radiant'
                : 'herodraft-choice-first-pick',
            ),
      );
      const old = spies.confirm;
      expect(old).not.toBeNull();
      accept({ ...state, draft_config: null }, false);
      expect(screen.queryByTestId('confirmation')).toBeNull();
      accept(state);
      await act(async () => {
        await old!();
      });
      expect(spies.post).not.toHaveBeenCalled();
      expect(spies.toast.error).not.toHaveBeenCalled();
      expect(spies.toast.success).not.toHaveBeenCalled();
    },
  );

  it('dismisses only draft-owned toasts and does not replay consumed events after recovery', () => {
    accept();
    render(tree());
    act(() =>
      useHeroDraftStore.setState({
        lastEvent: {
          event_type: 'hero_selected',
          draft_team: team,
          metadata: { hero_id: 1, action_type: 'pick' },
        } as never,
      }),
    );
    expect(spies.toast).toHaveBeenCalledOnce();
    accept({ ...draft, draft_config: null }, false);
    expect(spies.toast.dismiss).toHaveBeenCalledWith('draft-toast');
    expect(spies.toast.dismiss).not.toHaveBeenCalledWith();
    accept();
    expect(spies.toast).toHaveBeenCalledOnce();
  });

  it('offers the standalone fallback navigation from the unsupported page', async () => {
    spies.get.mockResolvedValue({
      data: {
        ...draft,
        draft_config: { ...fixture.draft_config, game_type: 2 },
      },
    });
    render(
      <MemoryRouter
        initialEntries={['/previous', `/herodraft/${fixture.id}`]}
        initialIndex={1}
      >
        <QueryClientProvider client={new QueryClient()}>
          <TooltipProvider>
            <SharedPopoverProvider>
              <Routes>
                <Route
                  path="/previous"
                  element={<div data-testid="previous" />}
                />
                <Route path="/herodraft/:id" element={<HeroDraftPage />} />
              </Routes>
            </SharedPopoverProvider>
          </TooltipProvider>
        </QueryClientProvider>
      </MemoryRouter>,
    );
    await screen.findByTestId('herodraft-modal');
    accept(
      { ...draft, draft_config: { ...fixture.draft_config, game_type: 2 } },
      false,
    );
    expect(screen.getByTestId('herodraft-unsupported')).toBeTruthy();
    expect(spies.grid).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('Return to bracket'));
    expect(await screen.findByTestId('previous')).toBeTruthy();
  });

  it('keeps the bracket return target after a supported draft becomes unsupported', () => {
    const onClose = vi.fn();
    const routed = { ...draft, tournament_id: 8 };
    accept(routed);
    render(
      <MemoryRouter initialEntries={['/tournament/8/bracket']}>
        <TooltipProvider>
          <SharedPopoverProvider>
            <Routes>
              <Route
                path="/tournament/8/bracket"
                element={
                  <HeroDraftModal draftId={fixture.id} open onClose={onClose} />
                }
              />
              <Route
                path="/tournament/8/bracket/match/:game"
                element={<div data-testid="match" />}
              />
            </Routes>
          </SharedPopoverProvider>
        </TooltipProvider>
      </MemoryRouter>,
    );
    accept({ ...routed, draft_config: null }, false);
    fireEvent.click(screen.getByText('Return to bracket'));
    expect(screen.getByTestId('match')).toBeTruthy();
    expect(onClose).not.toHaveBeenCalled();
  });
});
