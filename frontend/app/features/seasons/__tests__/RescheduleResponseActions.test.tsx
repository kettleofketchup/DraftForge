// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { respondReschedule, withdrawReschedule } from '../api';
import { RescheduleResponseActions } from '../components/RescheduleResponseActions';
import type { MatchViewerOut, ProposalOut } from '../schemas';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  respondReschedule: vi.fn(),
  withdrawReschedule: vi.fn(),
}));

const proposal: ProposalOut = {
  pk: 9,
  match_id: 40,
  proposed_at: '2026-12-08T01:30:00Z',
  proposed_by_team_id: 1,
  status: 'pending',
  created_at: '2026-12-01T00:00:00Z',
  responded_at: null,
};

function renderFor(flags: Partial<MatchViewerOut>) {
  const base = seasonMatch(40);
  renderWithClient(
    <RescheduleResponseActions
      season={seasonDetail()}
      match={seasonMatch(40, {
        pending_reschedule: {
          pk: 9,
          proposed_at: proposal.proposed_at,
          proposed_by_team_id: 1,
        },
        viewer: { ...base.viewer, ...flags },
      })}
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(respondReschedule).mockResolvedValue(proposal);
  vi.mocked(withdrawReschedule).mockResolvedValue(proposal);
});
afterEach(cleanup);

describe('RescheduleResponseActions', () => {
  it('shows nothing when both flags are off', () => {
    renderFor({});
    expect(screen.queryByTestId('season-match-reschedule-40')).toBeNull();
  });

  it('shows Accept and Decline only when can_respond_reschedule', async () => {
    renderFor({ can_respond_reschedule: true });
    expect(
      screen.queryByTestId('season-match-withdraw-reschedule-40'),
    ).toBeNull();
    fireEvent.click(screen.getByTestId('season-match-accept-reschedule-40'));
    await waitFor(() =>
      expect(respondReschedule).toHaveBeenCalledWith(7, 40, 9, {
        accept: true,
      }),
    );
    fireEvent.click(screen.getByTestId('season-match-decline-reschedule-40'));
    await waitFor(() =>
      expect(respondReschedule).toHaveBeenLastCalledWith(7, 40, 9, {
        accept: false,
      }),
    );
  });

  it('shows Withdraw only when can_withdraw_reschedule', async () => {
    renderFor({ can_withdraw_reschedule: true });
    expect(
      screen.queryByTestId('season-match-accept-reschedule-40'),
    ).toBeNull();
    fireEvent.click(screen.getByTestId('season-match-withdraw-reschedule-40'));
    await waitFor(() =>
      expect(withdrawReschedule).toHaveBeenCalledWith(7, 40, 9),
    );
  });
});
