// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { MmrApprovalModal } from '~/components/events/MmrApprovalModal';
import type { EventSignupType } from '~/components/events/schemas';
import { GAME_TYPE } from '~/components/game/constants';
import { TooltipProvider } from '~/components/ui/tooltip';
import { resetGameType, withGameType } from '~/test-utils/gameType';

afterEach(resetGameType);

vi.mock('~/components/ui/shared-popover-context', () => ({
  useSharedPopoverActions: () => ({
    showPlayerPopover: vi.fn(),
    hidePopover: vi.fn(),
    openPlayerModal: vi.fn(),
    openTeamModal: vi.fn(),
  }),
}));

vi.mock('~/features/league-stats/queries', () => ({
  usePlayerLeagueSummary: () => ({
    data: undefined,
    isLoading: false,
    isError: false,
  }),
}));

const signup = {
  id: 7,
  user: 5,
  username: 'player',
  user_avatar: null,
  user_data: null,
  dota_profile: null,
  org_user_mmr: null,
  suggested_mmr: 3200,
  suggested_mmr_range: [3000, 3500],
  suggested_mmr_range_source: 'medal',
  self_reported_rank: null,
  self_reported_rank_date: null,
} as unknown as EventSignupType;

function renderModal() {
  const onApprove = vi.fn().mockResolvedValue(true);
  const onReject = vi.fn();
  withGameType(GAME_TYPE.DOTA2);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <TooltipProvider>
        <MmrApprovalModal
          signup={signup}
          open
          onOpenChange={() => {}}
          onApprove={onApprove}
          onReject={onReject}
        />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return { onApprove, onReject };
}

const mmrInput = () => screen.getByTestId('mmr-input') as HTMLInputElement;

async function key(target: Element, init: KeyboardEventInit) {
  await act(async () => {
    fireEvent.keyDown(target, init);
  });
}

describe('MmrApprovalModal keyboard shortcuts', () => {
  it('focuses the MMR input with the suggestion selected', () => {
    renderModal();
    const input = mmrInput();
    expect(document.activeElement).toBe(input);
    expect(input.value).toBe('3200');
  });

  it('Enter away from the input opens the confirm step, Enter there approves', async () => {
    const { onApprove } = renderModal();
    const title = screen.getByText('player');
    await key(title, { key: 'Enter' });
    const confirm = await screen.findByTestId('mmr-confirm-approve');
    await key(confirm.closest('[role="alertdialog"]')!, { key: 'Enter' });
    expect(onApprove).toHaveBeenCalledWith(7, 3200, '');
  });

  it('Shift+R rejects, even from the MMR input', async () => {
    const { onReject } = renderModal();
    await key(mmrInput(), { key: 'R', shiftKey: true });
    expect(onReject).toHaveBeenCalledWith(7);
  });

  it('plain R neither rejects nor reaches the MMR input', () => {
    const { onReject } = renderModal();
    expect(fireEvent.keyDown(mmrInput(), { key: 'r' })).toBe(false);
    expect(fireEvent.keyDown(mmrInput(), { key: '4' })).toBe(true);
    expect(onReject).not.toHaveBeenCalled();
  });

  it('shows keycaps on the footer buttons', () => {
    renderModal();
    expect(
      screen.getByTestId('mmr-modal-approve').getAttribute('data-hotkey'),
    ).toBe('↵');
    const reject = screen.getByTestId('mmr-modal-reject');
    expect(reject.getAttribute('data-hotkey')).toBe('⇧R');
    expect(reject.getAttribute('aria-keyshortcuts')).toBe('Shift+R');
    expect(
      screen.getByTestId('mmr-modal-close').getAttribute('data-hotkey'),
    ).toBe('⎋');
  });
});
