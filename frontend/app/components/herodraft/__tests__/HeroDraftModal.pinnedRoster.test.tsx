// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

vi.mock('~/features/tournament-viewer/queries', () => ({
  useCanEditTournamentFromServer: () => false,
}));

vi.mock('react-router', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react-router')>()),
  useNavigate: () => vi.fn(),
}));

const gridTurn = vi.fn();
vi.mock('~/components/herodraft/HeroGrid', () => ({
  HeroGrid: (props: { isMyTurn?: boolean }) => {
    gridTurn(props.isMyTurn);
    return null;
  },
}));

import { initialChatState } from '~/components/herodraft/chat/chatState';
import { HeroDraftModal } from '~/components/herodraft/HeroDraftModal';
import { displayMembers } from '~/components/herodraft/pinnedTeam';
import { HeroDraftSchema } from '~/components/herodraft/schemas';
import type { HeroDraft } from '~/components/herodraft/types';
import { SharedPopoverProvider } from '~/components/ui/shared-popover-context';
import { TooltipProvider } from '~/components/ui/tooltip';
import { heroDraftSelectors, useHeroDraftStore } from '~/store/heroDraftStore';
import { useUserStore } from '~/store/userStore';
import { acceptedDraftState } from './supportedDraft';

const person = (pk: number, username: string) => ({
  pk,
  username,
  nickname: null,
  avatar: null,
});

const SUBSTITUTE = 21;
const REMOVED = 22;

/** Team 1's lineup was pinned with REMOVED; SUBSTITUTE replaced them afterwards. */
function pinnedDraft(): HeroDraft {
  const side = (id: number, live: number[], pinned: number[]) => ({
    id,
    tournament_team: 30 + id,
    captain: person(id, `c${id}`),
    team_name: `Team ${id} at lock`,
    members: live.map((pk) => person(pk, `u${pk}`)),
    is_first_pick: id === 1,
    is_radiant: id === 1,
    reserve_time_remaining: 5_000,
    is_ready: true,
    is_connected: true,
    team_state_id: `6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2c0${id}`,
    pinned_captain_id: id,
    pinned_member_ids: pinned,
    pinned_members: pinned.map((pk) => person(pk, `u${pk}`)),
  });
  return {
    id: 7,
    game: 99,
    tournament_id: 8,
    state: 'drafting',
    roll_winner: null,
    timer_enabled: true,
    draft_teams: [side(1, [1, SUBSTITUTE], [1, REMOVED]), side(2, [2], [2])],
    rounds: [
      {
        id: 1,
        round_number: 1,
        action_type: 'ban',
        hero_id: null,
        state: 'active',
        grace_time_ms: 0,
        started_at: null,
        completed_at: null,
        draft_team: 1,
        team_name: 'Team 1 at lock',
      },
    ],
    current_round: 0,
    created_at: '2026-11-20T00:00:00Z',
    updated_at: '2026-11-20T00:00:00Z',
  } as unknown as HeroDraft;
}

const originalDraft = useHeroDraftStore.getState();
const originalUser = useUserStore.getState();
afterEach(() => {
  useHeroDraftStore.setState(originalDraft, true);
  useUserStore.setState(originalUser, true);
  gridTurn.mockClear();
});

function turnFor(
  userId: number,
  draft: HeroDraft = pinnedDraft(),
): boolean | undefined {
  useUserStore.setState({ currentUser: person(userId, `u${userId}`) as never });
  useHeroDraftStore.setState({
    connect: vi.fn(),
    disconnect: vi.fn(),
    startHeartbeat: vi.fn(),
    status: 'connected',
    ...acceptedDraftState(draft),
    chat: { ...initialChatState, viewer: null },
  });
  render(
    <MemoryRouter>
      <TooltipProvider>
        <SharedPopoverProvider>
          <HeroDraftModal draftId={7} open onClose={() => {}} />
        </SharedPopoverProvider>
      </TooltipProvider>
    </MemoryRouter>,
  );
  expect(gridTurn).toHaveBeenCalled();
  return gridTurn.mock.calls.at(-1)?.[0];
}

describe('hero draft turn checks with a pinned lineup', () => {
  it('parses live and pinned rosters separately', () => {
    const team = HeroDraftSchema.parse(pinnedDraft()).draft_teams[0];
    expect(team.members.map((m) => m.pk)).toEqual([1, SUBSTITUTE]);
    expect(displayMembers(team).map((m) => m.pk)).toEqual([1, REMOVED]);
  });

  it('gives the live substitute the turn', () => {
    expect(turnFor(SUBSTITUTE)).toBe(true);
  });

  it('gives a member removed after the lock no turn', () => {
    expect(turnFor(REMOVED)).toBe(false);
  });

  it('keeps the store turn selector on the live roster', () => {
    const state = {
      ...useHeroDraftStore.getState(),
      draft: pinnedDraft(),
      tick: null,
    };
    expect(heroDraftSelectors.isMyTurn(state, SUBSTITUTE)).toBe(true);
    expect(heroDraftSelectors.isMyTurn(state, REMOVED)).toBe(false);
  });

  it('shows the recorded roster and captain in the top bar', () => {
    const draft = pinnedDraft();
    draft.draft_teams[0].captain = person(SUBSTITUTE, `u${SUBSTITUTE}`);
    draft.draft_teams[0].team_name = 'Renamed today';
    expect(turnFor(SUBSTITUTE, draft)).toBe(true);

    expect(
      screen.getByTestId('herodraft-team-a-captain-name'),
    ).toHaveTextContent('u1');
    expect(
      screen.getByTestId('herodraft-team-a-member-0-name'),
    ).toHaveTextContent(`u${REMOVED}`);
    expect(screen.queryByTestId('herodraft-team-a-member-1-name')).toBeNull();
    const topBar = screen.getByTestId('herodraft-team-a');
    expect(topBar).not.toHaveTextContent(`u${SUBSTITUTE}`);
    expect(topBar.querySelectorAll('[data-testid$="-avatar"]')).toHaveLength(2);
  });
});
