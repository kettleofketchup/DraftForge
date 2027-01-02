// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { enterResult } from '../api';
import { StaffResultDialog } from '../components/StaffResultDialog';
import type { SeasonMatchOut } from '../schemas';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({ enterResult: vi.fn() }));

const season = seasonDetail();

function renderDialog(over: Partial<SeasonMatchOut> = {}) {
  renderWithClient(
    <StaffResultDialog
      season={season}
      match={seasonMatch(40, over)}
      onOpenChange={vi.fn()}
    />,
  );
}

const pick = (game: number, side: 'a' | 'b') =>
  fireEvent.click(
    screen.getByTestId(`season-staff-result-game-${game}-${side}`),
  );
const submit = () =>
  fireEvent.click(screen.getByTestId('season-staff-result-submit'));

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(enterResult).mockResolvedValue(seasonMatch(40));
});
afterEach(cleanup);

describe('StaffResultDialog', () => {
  it('offers forfeit and double forfeit on regular matches', async () => {
    renderDialog();
    fireEvent.click(screen.getByTestId('season-staff-result-outcome-forfeit'));
    fireEvent.click(screen.getByTestId('season-staff-result-forfeit-b'));
    submit();
    await waitFor(() =>
      expect(enterResult).toHaveBeenCalledWith(7, 40, {
        forfeit_by: 2,
        double_forfeit: false,
      }),
    );
    fireEvent.click(screen.getByTestId('season-staff-result-outcome-double'));
    submit();
    await waitFor(() =>
      expect(enterResult).toHaveBeenLastCalledWith(7, 40, {
        forfeit_by: null,
        double_forfeit: true,
      }),
    );
  });

  it('hides forfeits on playoff matches', () => {
    renderDialog({ stage: 'playoff', best_of: 3 });
    expect(screen.queryByTestId('season-staff-result-outcome')).toBeNull();
    expect(screen.getByTestId('season-staff-result-games')).toBeInTheDocument();
  });

  it('accepts a Bo5 playoff result', async () => {
    renderDialog({ stage: 'playoff', best_of: 5 });
    pick(1, 'a');
    pick(2, 'b');
    pick(3, 'a');
    fireEvent.click(screen.getByTestId('season-staff-result-add-game'));
    pick(4, 'a');
    submit();
    await waitFor(() =>
      expect(enterResult).toHaveBeenCalledWith(7, 40, {
        games: [1, 2, 1, 1].map((w) => ({
          winner_team_id: w,
          steam_match_id: null,
        })),
        forfeit_by: null,
        double_forfeit: false,
      }),
    );
  });

  it('rejects a playoff draw client-side', async () => {
    renderDialog({ stage: 'playoff', best_of: 3 });
    pick(1, 'a');
    pick(2, 'b');
    submit();
    expect(
      await screen.findByTestId('season-staff-result-error'),
    ).toHaveTextContent('The winner needs exactly 2 game wins.');
    expect(enterResult).not.toHaveBeenCalled();
  });

  it('pre-fills the reported games', () => {
    renderDialog({
      status: 'reported',
      reported_games: [
        { winner_team_id: 2, steam_match_id: 99 },
        { winner_team_id: 2, steam_match_id: null },
      ],
    });
    expect(screen.getByTestId('season-staff-result-game-1-b')).toHaveAttribute(
      'data-state',
      'on',
    );
    expect(screen.getByTestId('season-staff-result-game-1-steam')).toHaveValue(
      '99',
    );
  });

  it('is a correction on a decided match, pre-filled with its games', () => {
    renderDialog({
      status: 'completed',
      games: [
        { number: 1, winner_id: 1, steam_match_id: null },
        { number: 2, winner_id: 1, steam_match_id: null },
      ],
    });
    expect(screen.getByTestId('season-staff-result-submit')).toHaveTextContent(
      'Save correction',
    );
    expect(screen.getByTestId('season-staff-result-game-2-a')).toHaveAttribute(
      'data-state',
      'on',
    );
  });
});
