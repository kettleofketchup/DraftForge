// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { reportMatch } from '../api';
import { ReportResultDialog } from '../components/ReportResultDialog';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({ reportMatch: vi.fn() }));

const season = seasonDetail();

function renderDialog(bestOf = 3) {
  const match = seasonMatch(40, { best_of: bestOf });
  renderWithClient(
    <ReportResultDialog season={season} match={match} onOpenChange={vi.fn()} />,
  );
}

const pick = (game: number, side: 'a' | 'b') =>
  fireEvent.click(screen.getByTestId(`season-report-game-${game}-${side}`));

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(reportMatch).mockResolvedValue(seasonMatch(40));
});
afterEach(cleanup);

describe('ReportResultDialog', () => {
  it('starts a Bo3 with two game rows, each with a winner toggle and a Steam id', () => {
    renderDialog(3);
    expect(screen.getByTestId('season-report-game-1')).toBeInTheDocument();
    expect(screen.getByTestId('season-report-game-2')).toBeInTheDocument();
    expect(screen.queryByTestId('season-report-game-3')).toBeNull();
    expect(
      screen.getByTestId('season-report-game-1-steam'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('season-report-game-1-a')).toHaveTextContent(
      'Team 1',
    );
  });

  it('sends the games with Steam ids', async () => {
    renderDialog(3);
    pick(1, 'a');
    pick(2, 'b');
    fireEvent.click(screen.getByTestId('season-report-add-game'));
    pick(3, 'a');
    fireEvent.change(screen.getByTestId('season-report-game-1-steam'), {
      target: { value: '7712345678' },
    });
    fireEvent.click(screen.getByTestId('season-report-submit'));
    await waitFor(() =>
      expect(reportMatch).toHaveBeenCalledWith(7, 40, {
        games: [
          { winner_team_id: 1, steam_match_id: 7712345678 },
          { winner_team_id: 2, steam_match_id: null },
          { winner_team_id: 1, steam_match_id: null },
        ],
      }),
    );
  });

  it('refuses an unfinished Bo3 with the server rule', async () => {
    renderDialog(3);
    pick(1, 'a');
    pick(2, 'b');
    fireEvent.click(screen.getByTestId('season-report-submit'));
    expect(await screen.findByTestId('season-report-error')).toHaveTextContent(
      'The winner needs exactly 2 game wins.',
    );
    expect(reportMatch).not.toHaveBeenCalled();
  });

  it('requires a winner for every game and a numeric Steam id', async () => {
    renderDialog(2);
    pick(1, 'a');
    fireEvent.click(screen.getByTestId('season-report-submit'));
    expect(await screen.findByTestId('season-report-error')).toHaveTextContent(
      'Pick the winner of every game.',
    );
    pick(2, 'b');
    fireEvent.change(screen.getByTestId('season-report-game-2-steam'), {
      target: { value: 'abc' },
    });
    fireEvent.click(screen.getByTestId('season-report-submit'));
    expect(await screen.findByTestId('season-report-error')).toHaveTextContent(
      'Steam match ids',
    );
    expect(reportMatch).not.toHaveBeenCalled();
  });

  it('accepts a Bo2 draw', async () => {
    renderDialog(2);
    pick(1, 'a');
    pick(2, 'b');
    fireEvent.click(screen.getByTestId('season-report-submit'));
    await waitFor(() => expect(reportMatch).toHaveBeenCalledTimes(1));
  });
});
