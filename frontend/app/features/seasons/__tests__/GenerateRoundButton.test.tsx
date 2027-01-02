// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { generateRound, getSeasonMatches } from '../api';
import { GenerateRoundButton } from '../components/GenerateRoundButton';
import type { SeasonDetail, SeasonMatchOut } from '../schemas';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  generateRound: vi.fn(),
  getSeasonMatches: vi.fn(),
}));

const admin = (over: Partial<SeasonDetail> = {}) =>
  seasonDetail({
    format: 'swiss',
    swiss_rounds: 5,
    current_round: 2,
    status: 'regular_season',
    viewer: { ...seasonDetail().viewer, can_manage: true, can_staff: true },
    ...over,
  });

const round2 = (status: SeasonMatchOut['status']) => [
  seasonMatch(1, { round: 1, status: 'completed' }),
  seasonMatch(2, { round: 2, status: 'completed' }),
  seasonMatch(3, { round: 2, status }),
];

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(getSeasonMatches).mockResolvedValue(round2('cancelled'));
  vi.mocked(generateRound).mockResolvedValue([]);
});
afterEach(cleanup);

describe('GenerateRoundButton', () => {
  it('is hidden for round robin seasons, non-admins and the last round', () => {
    for (const season of [
      admin({ format: 'single_round_robin', swiss_rounds: null }),
      admin({ viewer: seasonDetail().viewer }),
      admin({ current_round: 5 }),
      admin({ status: 'playoffs' }),
    ]) {
      renderWithClient(<GenerateRoundButton season={season} />);
      expect(screen.queryByTestId('season-generate-round')).toBeNull();
      cleanup();
    }
  });

  it('is disabled while the current round has open matches', async () => {
    vi.mocked(getSeasonMatches).mockResolvedValue(round2('reported'));
    renderWithClient(<GenerateRoundButton season={admin()} />);
    const button = screen.getByTestId('season-generate-round-button');
    expect(button).toHaveTextContent('Generate round 3');
    await screen.findByText(/must be completed/);
    expect(button).toBeDisabled();
  });

  it('generates the next round through a confirm dialog', async () => {
    renderWithClient(<GenerateRoundButton season={admin()} />);
    const button = screen.getByTestId('season-generate-round-button');
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    fireEvent.click(screen.getByTestId('season-generate-round-confirm'));
    await waitFor(() =>
      expect(generateRound).toHaveBeenCalledWith(7, { round: 3 }),
    );
  });

  it('toasts the server code on round_incomplete', async () => {
    vi.mocked(generateRound).mockRejectedValue({
      response: {
        data: { detail: 'Round 2 is not finished.', code: 'round_incomplete' },
      },
    });
    renderWithClient(<GenerateRoundButton season={admin()} />);
    const button = screen.getByTestId('season-generate-round-button');
    await waitFor(() => expect(button).toBeEnabled());
    fireEvent.click(button);
    fireEvent.click(screen.getByTestId('season-generate-round-confirm'));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'Round 2 is not finished. (round_incomplete)',
      ),
    );
  });
});
