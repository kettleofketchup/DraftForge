// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import { type ReactElement } from 'react';
import { MemoryRouter } from 'react-router';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import { useUserStore } from '~/store/userStore';
import { submitChoice, submitPick } from '../api';
import { initialChatState } from '../chat/chatState';
import { HeroDraftContent } from '../HeroDraftContent';
import type { HeroDraftPresentation } from '../presentation';
import { DOTA_PRESENTATION } from '../presentation';
import { SYNTHETIC_PRESENTATION } from '../presentation/__tests__/fixtures';
import type { ChatMessage, HeroDraft } from '../types';
import {
  ACCEPTED_DOTA_CONFIG,
  TEST_DISPATCH_TOKEN,
  acceptedDraftState,
} from './supportedDraft';

vi.mock('~/features/tournament-viewer/queries', () => ({
  useCanEditTournamentFromServer: () => false,
}));

vi.mock('sonner', () => ({
  toast: Object.assign(vi.fn(), {
    success: vi.fn(),
    error: vi.fn(),
    warning: vi.fn(),
    info: vi.fn(),
    dismiss: vi.fn(),
  }),
}));
vi.mock('../api', () => ({
  submitChoice: vi.fn().mockResolvedValue({}),
  submitPick: vi.fn().mockResolvedValue({}),
  pauseDraft: vi.fn(),
  resumeDraft: vi.fn(),
  setReady: vi.fn(),
  triggerRoll: vi.fn(),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
const originalDraft = useHeroDraftStore.getState();
const originalUser = useUserStore.getState();
const connect = vi.fn();
const reset = vi.fn();

function draftIn(state: HeroDraft['state'] = 'drafting'): HeroDraft {
  return {
    id: 7,
    game: 99,
    draft_config: ACCEPTED_DOTA_CONFIG,
    configuration_revision: 1,
    tournament_id: 8,
    state,
    roll_winner: null,
    timer_enabled: false,
    draft_teams: [1, 2].map((id) => ({
      id,
      tournament_team: 30 + id,
      captain: { pk: id, username: `c${id}`, nickname: null, avatar: null },
      members: [
        { pk: id * 10, username: `m${id}`, nickname: null, avatar: null },
      ],
      team_name: `Team ${id}`,
      is_first_pick: id === 1,
      is_radiant: id === 1,
      reserve_time_remaining: 5000,
      is_ready: true,
      is_connected: true,
    })),
    rounds: [
      {
        id: 101,
        draft_team: 1,
        round_number: 1,
        action_type: 'pick',
        hero_id: 9001,
        state: 'completed',
        started_at: null,
        completed_at: null,
      },
      {
        id: 102,
        draft_team: 1,
        round_number: 2,
        action_type: 'pick',
        hero_id: null,
        state: 'active',
        started_at: null,
        completed_at: null,
      },
    ],
    current_round: 1,
    created_at: '2026-11-20T00:00:00Z',
    updated_at: '2026-11-20T00:00:00Z',
  } as HeroDraft;
}

function message(kind: ChatMessage['kind'] = 'suggest_pick'): ChatMessage {
  return {
    id: kind,
    channel: 'team',
    team_id: 1,
    kind,
    hero_id: 1,
    body: '',
    created_at: '2026-11-20T18:00:00.000000Z',
    sender: { pk: 10, username: 'member', nickname: null, avatar: null },
  };
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', ResizeObserverStub);
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      matches: true,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    })),
  );
  Element.prototype.scrollIntoView = vi.fn();
  useUserStore.setState({
    currentUser: { pk: 1, username: 'captain' } as never,
  });
  useHeroDraftStore.setState({
    connect,
    reset,
    startHeartbeat: vi.fn(),
    status: 'connected',
    ...acceptedDraftState(draftIn()),
    lastEvent: null,
    selectedHeroId: null,
    chat: {
      ...initialChatState,
      viewer: {
        role: 'member',
        team_id: 1,
        can_post_team: true,
        can_post_all: true,
      },
    },
  });
});
afterEach(() => {
  cleanup();
  useHeroDraftStore.setState(originalDraft, true);
  useUserStore.setState(originalUser, true);
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function tree(
  presentation: HeroDraftPresentation | null = SYNTHETIC_PRESENTATION,
  embedded = false,
) {
  return (
    <MemoryRouter>
      <TooltipProvider>
        <SharedPopoverProvider>
          <HeroDraftContent
            draftId={7}
            token={TEST_DISPATCH_TOKEN}
            onReconnect={() => {}}
            onClose={() => {}}
            presentation={presentation ?? DOTA_PRESENTATION}
            embedded={embedded}
          />
        </SharedPopoverProvider>
      </TooltipProvider>
    </MemoryRouter>
  );
}

function heroEvent(heroId: number | null) {
  act(() =>
    useHeroDraftStore.setState({
      lastEvent: {
        event_type: 'hero_selected',
        metadata: { hero_id: heroId, action_type: 'pick' },
      } as never,
    }),
  );
}

function toastProps() {
  return (
    vi.mocked(toast).mock.calls.at(-1)?.[0] as ReactElement<{
      heroName: string;
      heroId: number | null;
      hero?: { iconUrl: string | null };
    }>
  ).props;
}

describe('complete modal presentation', () => {
  it.each([false, true])(
    'injects confirmation, history, toast, chat and completion (embedded=%s)',
    (embedded) => {
      const view = render(tree(SYNTHETIC_PRESENTATION, embedded));
      fireEvent.click(screen.getByTestId('herodraft-hero-1'));
      expect(screen.getByTestId('herodraft-confirm-hero')).toHaveTextContent(
        'Synthetic One',
      );
      expect(
        screen.getByTestId('herodraft-confirm-hero').querySelector('img'),
      ).toHaveAttribute('src', '/synthetic-one-icon.png');
      fireEvent.click(screen.getByTestId('herodraft-confirm-cancel'));
      heroEvent(1);
      expect(toastProps()).toMatchObject({
        heroName: 'Synthetic One',
        heroId: 1,
        hero: { iconUrl: '/synthetic-one-icon.png' },
      });

      const updatedHero = {
        ...SYNTHETIC_PRESENTATION.catalog.heroes[0],
        name: 'Updated One',
        iconUrl: '/updated-icon.png',
      };
      const updated: HeroDraftPresentation = {
        ...SYNTHETIC_PRESENTATION,
        catalog: {
          ...SYNTHETIC_PRESENTATION.catalog,
          getHero: (id) =>
            id === 1 ? updatedHero : SYNTHETIC_PRESENTATION.catalog.getHero(id),
        },
      };
      fireEvent.click(screen.getByTestId('herodraft-hero-1'));
      const toastCount = vi.mocked(toast).mock.calls.length;
      view.rerender(tree(updated, embedded));
      expect(screen.getByTestId('herodraft-confirm-hero')).toHaveTextContent(
        'Updated One',
      );
      expect(vi.mocked(toast).mock.calls).toHaveLength(toastCount);
      heroEvent(1);
      expect(toastProps()).toMatchObject({
        heroName: 'Updated One',
        heroId: 1,
        hero: { iconUrl: '/updated-icon.png' },
      });
      fireEvent.click(screen.getByTestId('herodraft-hero-1'));
      expect(screen.getByTestId('herodraft-confirm-hero')).toHaveTextContent(
        'Updated One',
      );
      expect(
        screen.getByTestId('herodraft-confirm-hero').querySelector('img'),
      ).toHaveAttribute('src', '/updated-icon.png');
      fireEvent.click(screen.getByTestId('herodraft-confirm-cancel'));
      expect(connect).not.toHaveBeenCalled();
      expect(reset).not.toHaveBeenCalled();

      act(() =>
        useHeroDraftStore.setState((s) => ({
          chat: { ...s.chat, live: { message: message() } },
        })),
      );
      expect(screen.getByTestId('herodraft-chat-preview')).toHaveTextContent(
        'Updated One',
      );
      fireEvent.contextMenu(screen.getByTestId('herodraft-hero-1'));
      expect(screen.getByRole('menu')).toHaveTextContent('Updated One');
      expect(screen.getByRole('menu').querySelector('img')).toHaveAttribute(
        'src',
        '/updated-icon.png',
      );
      fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' });
      act(() =>
        useHeroDraftStore.setState({
          draft: {
            ...draftIn(),
            rounds: [
              { ...draftIn().rounds[0], hero_id: 1 },
              draftIn().rounds[1],
            ],
          },
        }),
      );
      fireEvent.click(screen.getByTestId('herodraft-history-btn'));
      expect(
        screen.getByRole('dialog', { name: 'Draft History' }),
      ).toHaveTextContent('Updated One');
      fireEvent.keyDown(screen.getByRole('dialog', { name: 'Draft History' }), {
        key: 'Escape',
      });
      act(() =>
        useHeroDraftStore.setState((s) => ({
          chat: {
            ...s.chat,
            panelOpen: true,
            messages: [message(), message('unsuggest_pick')],
          },
        })),
      );
      expect(
        screen.getByTestId('herodraft-chat-suggestion-suggest_pick'),
      ).toHaveTextContent('Updated One');
      expect(
        screen.getByTestId('herodraft-chat-withdrawal-unsuggest_pick'),
      ).toHaveTextContent('Updated One');
      act(() =>
        useHeroDraftStore.setState({
          draft: {
            ...draftIn('completed'),
            rounds: [{ ...draftIn().rounds[0], hero_id: 1 }],
          },
        }),
      );
      expect(
        screen
          .getByTestId('completed-draft-radiant-pick-0')
          .querySelector('img'),
      ).toHaveAttribute('alt', 'Updated One');
      expect(
        screen
          .getByTestId('completed-draft-radiant-pick-0')
          .querySelector('img'),
      ).toHaveAttribute('src', '/updated-icon.png');
      expect(screen.queryByText('Anti-Mage')).toBeNull();
    },
  );

  it.each([
    ['radiant', 'Team A'],
    ['dire', 'Team B'],
    ['first', 'First Pick'],
    ['second', 'Second Pick'],
  ] as const)('preserves %s choice payload', async (value, label) => {
    const draft = draftIn('choosing');
    draft.draft_teams[0].is_first_pick = null;
    draft.draft_teams[0].is_radiant = null;
    draft.roll_winner = draft.draft_teams[0];
    useHeroDraftStore.setState({ draft });
    render(tree());
    fireEvent.click(
      screen.getByTestId(
        `herodraft-choice-${value === 'first' || value === 'second' ? `${value}-pick` : value}`,
      ),
    );
    expect(
      screen.getByTestId('herodraft-confirm-choice-description'),
    ).toHaveTextContent(label);
    await act(async () =>
      fireEvent.click(screen.getByTestId('herodraft-confirm-choice-submit')),
    );
    expect(submitChoice).toHaveBeenCalledWith(
      TEST_DISPATCH_TOKEN,
      value === 'first' || value === 'second' ? 'pick_order' : 'side',
      value,
    );
  });

  it.each([
    ['radiant', 'Team A'],
    ['dire', 'Team B'],
  ] as const)('labels the remaining %s choice', (value, label) => {
    const draft = draftIn('choosing');
    draft.draft_teams[0].is_radiant = null;
    draft.draft_teams[1].is_radiant = null;
    draft.roll_winner = draft.draft_teams[1];
    useHeroDraftStore.setState({ draft });
    render(tree());
    expect(
      screen.getByTestId(`herodraft-remaining-${value}`),
    ).toHaveTextContent(label);
    fireEvent.click(screen.getByTestId(`herodraft-remaining-${value}`));
    expect(
      screen.getByTestId('herodraft-confirm-choice-description'),
    ).toHaveTextContent(label);
  });

  it.each([10, 2, 99])(
    'does not grant captain confirmation to user %s',
    (pk) => {
      useUserStore.setState({
        currentUser: { pk, username: 'viewer' } as never,
      });
      useHeroDraftStore.setState((s) => ({
        chat: {
          ...s.chat,
          viewer: {
            role: pk === 99 ? 'spectator' : 'member',
            team_id: pk === 99 ? null : 1,
            can_post_team: pk !== 99,
            can_post_all: pk !== 99,
          },
        },
      }));
      render(tree());
      fireEvent.click(screen.getByTestId('herodraft-hero-1'));
      expect(screen.queryByTestId('herodraft-confirm-dialog')).toBeNull();
      if (pk === 10) {
        act(() =>
          useHeroDraftStore.setState((s) => ({
            chat: { ...s.chat, panelOpen: true, messages: [message()] },
          })),
        );
        fireEvent.click(
          screen.getByTestId('herodraft-chat-suggestion-suggest_pick'),
        );
        expect(useHeroDraftStore.getState().selectedHeroId).toBe(1);
        expect(screen.queryByTestId('herodraft-confirm-dialog')).toBeNull();
      }
      if (pk === 99) {
        fireEvent.contextMenu(screen.getByTestId('herodraft-hero-1'));
        expect(screen.queryByRole('menu')).toBeNull();
      }
      expect(submitPick).not.toHaveBeenCalled();
    },
  );

  it('retains unavailable and paused restrictions and captain numeric submission', async () => {
    render(tree());
    fireEvent.click(screen.getByTestId('herodraft-hero-9001'));
    expect(screen.queryByTestId('herodraft-confirm-dialog')).toBeNull();
    act(() => useHeroDraftStore.setState({ draft: draftIn('paused') }));
    expect(screen.getByTestId('herodraft-paused-overlay')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('herodraft-hero-1'));
    expect(screen.queryByTestId('herodraft-confirm-dialog')).toBeNull();
    act(() => useHeroDraftStore.setState({ draft: draftIn() }));
    fireEvent.click(screen.getByTestId('herodraft-hero-1'));
    await act(async () =>
      fireEvent.click(screen.getByTestId('herodraft-confirm-submit')),
    );
    expect(submitPick).toHaveBeenCalledWith(TEST_DISPATCH_TOKEN, 1);
  });

  it('keeps unknown confirmation and toast fallbacks scoped instead of leaking Dota metadata', () => {
    useHeroDraftStore.setState((s) => ({
      chat: {
        ...s.chat,
        panelOpen: true,
        messages: [{ ...message(), hero_id: 2 }],
      },
    }));
    render(tree());
    fireEvent.click(
      screen.getByTestId('herodraft-chat-suggestion-suggest_pick'),
    );
    expect(screen.getByTestId('herodraft-confirm-hero')).toHaveTextContent(
      'Unknown Hero',
    );
    expect(
      screen.getByTestId('herodraft-confirm-hero').querySelector('img'),
    ).toBeNull();
    expect(
      within(screen.getByTestId('herodraft-confirm-hero')).getByTestId(
        'hero-name-tile',
      ),
    ).toHaveTextContent('?');
    heroEvent(2);
    expect(toastProps()).toMatchObject({
      heroName: 'Unknown Hero',
      heroId: 2,
      hero: undefined,
    });
    expect(screen.queryByText('Axe')).toBeNull();
  });

  it('keeps default Dota and unknown/null toast fallbacks', () => {
    render(tree(null));
    fireEvent.click(screen.getByTestId('herodraft-hero-1'));
    expect(screen.getByTestId('herodraft-confirm-hero')).toHaveTextContent(
      'Anti-Mage',
    );
    heroEvent(99999);
    expect(toastProps()).toMatchObject({
      heroName: 'Unknown Hero',
      heroId: 99999,
      hero: undefined,
    });
    heroEvent(null);
    expect(toastProps()).toMatchObject({
      heroName: 'Unknown Hero',
      heroId: null,
      hero: undefined,
    });
  });
});
