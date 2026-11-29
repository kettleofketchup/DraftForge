// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TooltipProvider } from '~/components/ui/tooltip';
import { useUserStore } from '~/store/userStore';
import { UndoPickButton } from '../buttons/undoPickButton';

const { undoLastPick, canManage, toast } = vi.hoisted(() => ({
  undoLastPick: vi.fn(),
  canManage: { value: true },
  toast: { success: vi.fn(), error: vi.fn() },
}));

vi.mock('~/components/api/api', () => ({ undoLastPick }));
vi.mock('sonner', () => ({ toast }));
vi.mock('~/hooks/useCanManageTournament', () => ({
  useCanManageCurrentTournament: () => canManage.value,
}));
vi.mock('~/store/userStore', async () => {
  const { create } = await import('zustand');
  const store = create(() => ({
    draft: { pk: 5 } as { pk?: number } | null,
    curDraftRound: { pk: 9, choice: 42 } as {
      pk: number;
      choice?: number | null;
    } | null,
    setTournament: vi.fn(),
    setDraft: vi.fn(),
    setCurDraftRound: vi.fn(),
  }));
  return { useUserStore: store };
});

const renderButton = () =>
  render(
    <TooltipProvider>
      <UndoPickButton />
    </TooltipProvider>,
  );

const setStore = (state: object) =>
  (useUserStore as unknown as { setState: (s: object) => void }).setState(
    state,
  );

describe('UndoPickButton', () => {
  beforeEach(() => {
    undoLastPick.mockReset();
    canManage.value = true;
    setStore({ draft: { pk: 5 }, curDraftRound: { pk: 9, choice: 42 } });
  });

  it('is hidden from users who cannot manage the tournament', () => {
    canManage.value = false;
    renderButton();
    expect(screen.queryByTestId('undoPickButton')).toBeNull();
  });

  it('is hidden from staff until the current round has a pick', () => {
    setStore({ curDraftRound: { pk: 9, choice: null } });
    renderButton();
    expect(screen.queryByTestId('undoPickButton')).toBeNull();
  });

  it('cancelling the confirmation undoes nothing', async () => {
    renderButton();
    fireEvent.click(screen.getByTestId('undoPickButton'));
    fireEvent.click(await screen.findByTestId('cancelUndoPickButton'));
    await waitFor(() =>
      expect(screen.queryByTestId('confirmUndoPickButton')).toBeNull(),
    );
    expect(undoLastPick).not.toHaveBeenCalled();
  });

  it('confirming undoes the last pick of this draft', async () => {
    undoLastPick.mockResolvedValue({ pk: 1, draft: { pk: 5 } });
    renderButton();
    fireEvent.click(screen.getByTestId('undoPickButton'));
    fireEvent.click(await screen.findByTestId('confirmUndoPickButton'));
    await waitFor(() =>
      expect(undoLastPick).toHaveBeenCalledWith({ draft_pk: 5 }),
    );
  });
});
