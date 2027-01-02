// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useHeroDraftStore } from '~/store/heroDraftStore';
import { useUserStore } from '~/store/userStore';
import { initialChatState } from '../chat/chatState';
import { HeroDraftContent } from '../HeroDraftContent';
import {
  DEADLOCK_ASSET_BASE,
  DEADLOCK_PRESENTATION,
} from '../presentation/__tests__/fixtures';
import type { HeroDraft } from '../types';
import { TEST_DISPATCH_TOKEN, acceptedDraftState } from './supportedDraft';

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

const player = (pk: number) => ({
  pk,
  username: `p${pk}`,
  nickname: null,
  avatar: null,
});

function deadlockDraft(): HeroDraft {
  return {
    id: 7,
    game: 99,
    tournament_id: 8,
    state: 'drafting',
    roll_winner: null,
    timer_enabled: false,
    draft_teams: [1, 2].map((id) => ({
      id,
      tournament_team: 30 + id,
      captain: player(id),
      members: [1, 2, 3, 4, 5].map((n) => player(id * 10 + n)),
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
        hero_id: null,
        state: 'active',
        started_at: null,
        completed_at: null,
      },
    ],
    current_round: 0,
    created_at: '2026-12-10T00:00:00Z',
    updated_at: '2026-12-10T00:00:00Z',
  } as HeroDraft;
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
    connect: vi.fn(),
    reset: vi.fn(),
    startHeartbeat: vi.fn(),
    status: 'connected',
    ...acceptedDraftState(deadlockDraft()),
    lastEvent: null,
    selectedHeroId: null,
    chat: { ...initialChatState },
  });
});
afterEach(() => {
  cleanup();
  useHeroDraftStore.setState(originalDraft, true);
  useUserStore.setState(originalUser, true);
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function renderContent() {
  return render(
    <MemoryRouter>
      <TooltipProvider>
        <SharedPopoverProvider>
          <HeroDraftContent
            draftId={7}
            token={TEST_DISPATCH_TOKEN}
            onReconnect={() => {}}
            onClose={() => {}}
            presentation={DEADLOCK_PRESENTATION}
            embedded={false}
          />
        </SharedPopoverProvider>
      </TooltipProvider>
    </MemoryRouter>,
  );
}

describe('Deadlock confirmation and toast visuals', () => {
  it('renders the deadlock-api icon in the Deadlock pick confirm dialog', () => {
    renderContent();
    fireEvent.click(screen.getByTestId('herodraft-hero-1'));
    const confirm = screen.getByTestId('herodraft-confirm-hero');
    expect(confirm).toHaveTextContent('Nurse Harrow');
    expect(confirm.querySelector('img')).toHaveAttribute(
      'src',
      `${DEADLOCK_ASSET_BASE}/test_hero_1_sm.webp`,
    );
    expect(document.querySelector('img[src*="placeholder-hero"]')).toBeNull();
    expect(document.querySelector('img[src*="steamstatic"]')).toBeNull();
  });

  it('falls back to the full name when the confirm icon fails', () => {
    renderContent();
    fireEvent.click(screen.getByTestId('herodraft-hero-1'));
    const confirm = screen.getByTestId('herodraft-confirm-hero');
    fireEvent.error(confirm.querySelector('img')!);
    expect(within(confirm).getByTestId('hero-name-tile')).toHaveTextContent(
      'Nurse Harrow',
    );
  });

  it('renders the deadlock-api icon for a Deadlock hero_selected toast', () => {
    renderContent();
    act(() =>
      useHeroDraftStore.setState({
        lastEvent: {
          event_type: 'hero_selected',
          metadata: { hero_id: 2, action_type: 'ban' },
        } as never,
      }),
    );
    const element = vi.mocked(toast).mock.calls.at(-1)?.[0] as ReactElement;
    const { container } = render(element);
    const visual = within(container).getByTestId('hero-visual');
    expect(visual.querySelector('img')).toHaveAttribute(
      'src',
      `${DEADLOCK_ASSET_BASE}/test_hero_2_sm.webp`,
    );
    expect(container).toHaveTextContent('Deadman Danny');
  });
});
