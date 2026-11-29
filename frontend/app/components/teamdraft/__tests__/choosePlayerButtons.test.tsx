// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import type { UserType } from '~/index';
import { useUserStore } from '~/store/userStore';
import { ChoosePlayerButton } from '../buttons/choosePlayerButtons';

const { canManage } = vi.hoisted(() => ({ canManage: { value: false } }));

vi.mock('~/hooks/useCanManageTournament', () => ({
  useCanManageCurrentTournament: () => canManage.value,
}));
vi.mock('../hooks/choosePlayerHook', () => ({ choosePlayerHook: vi.fn() }));
vi.mock('~/store/draftWebSocketStore', () => ({
  draftWsSelectors: { timerEnabled: () => false, activeRoundPk: () => null },
  useDraftWebSocketStore: (sel: () => unknown) => sel(),
}));
vi.mock('~/store/userStore', async () => {
  const { create } = await import('zustand');
  const store = create(() => ({
    tournament: {} as object,
    currentUser: null as { pk: number } | null,
    curDraftRound: null as object | null,
    draft: { pk: 5 },
    setTournament: vi.fn(),
    setCurDraftRound: vi.fn(),
    setDraft: vi.fn(),
    autoRefreshDraft: null,
  }));
  return { useUserStore: store };
});

const CAPTAIN_ON_CLOCK = 10;
const OTHER_CAPTAIN = 11;
const PLAYER = 12;

const setStore = (state: object) =>
  (useUserStore as unknown as { setState: (s: object) => void }).setState(
    state,
  );

const renderButton = () =>
  render(
    <MemoryRouter>
      <TooltipProvider>
        <ChoosePlayerButton user={{ pk: 99, username: 'p' } as UserType} />
      </TooltipProvider>
    </MemoryRouter>,
  );

describe('ChoosePlayerButton', () => {
  beforeEach(() => {
    canManage.value = false;
    setStore({
      tournament: {
        teams: [
          { captain: { pk: CAPTAIN_ON_CLOCK } },
          { captain: { pk: OTHER_CAPTAIN } },
        ],
      },
      curDraftRound: { pk: 1, captain: { pk: CAPTAIN_ON_CLOCK }, choice: null },
    });
  });

  it('lets the captain on the clock pick', () => {
    setStore({ currentUser: { pk: CAPTAIN_ON_CLOCK } });
    renderButton();
    expect(screen.getByTestId('pickPlayerButton')).toBeTruthy();
  });

  it('shows another captain "Not Your Turn" instead of a pick button', () => {
    setStore({ currentUser: { pk: OTHER_CAPTAIN } });
    renderButton();
    expect(screen.getByTestId('pickDisabledNotYourTurn')).toBeTruthy();
    expect(screen.queryByTestId('pickPlayerButton')).toBeNull();
  });

  it('shows a logged-in non-captain "Not Allowed"', () => {
    setStore({ currentUser: { pk: PLAYER } });
    renderButton();
    expect(screen.getByTestId('pickDisabledWaiting')).toBeTruthy();
    expect(screen.queryByTestId('pickPlayerButton')).toBeNull();
  });

  it('lets staff pick for any captain', () => {
    canManage.value = true;
    setStore({ currentUser: { pk: PLAYER } });
    renderButton();
    expect(screen.getByTestId('pickPlayerButton')).toBeTruthy();
  });
});
