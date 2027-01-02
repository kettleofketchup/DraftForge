// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { cancelMatch } from '../api';
import { CancelMatchDialog } from '../components/CancelMatchDialog';
import { MatchActions } from '../components/MatchActions';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({ cancelMatch: vi.fn() }));

const admin = seasonDetail({
  viewer: { ...seasonDetail().viewer, can_staff: true, can_manage: true },
});

function renderDialog() {
  renderWithClient(
    <CancelMatchDialog
      season={admin}
      match={seasonMatch(40)}
      onOpenChange={vi.fn()}
    />,
  );
}

const confirm = () =>
  fireEvent.click(screen.getByTestId('season-cancel-confirm'));

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(cancelMatch).mockResolvedValue(seasonMatch(40));
});
afterEach(cleanup);

describe('CancelMatchDialog', () => {
  it('is offered for regular matches only', () => {
    const viewer = { ...seasonMatch(1).viewer, can_staff: true };
    renderWithClient(
      <MatchActions season={admin} match={seasonMatch(40, { viewer })} />,
    );
    expect(screen.getByTestId('season-match-cancel-40')).toBeInTheDocument();
    cleanup();
    renderWithClient(
      <MatchActions
        season={admin}
        match={seasonMatch(40, { viewer, stage: 'playoff', best_of: 3 })}
      />,
    );
    expect(screen.queryByTestId('season-match-cancel-40')).toBeNull();
  });

  it('requires a reason', async () => {
    renderDialog();
    confirm();
    expect(await screen.findByRole('alert')).toHaveTextContent('Give a reason');
    expect(cancelMatch).not.toHaveBeenCalled();
  });

  it('blocks a reason over the generated limit', async () => {
    renderDialog();
    fireEvent.change(screen.getByTestId('season-cancel-reason'), {
      target: { value: 'x'.repeat(501) },
    });
    confirm();
    expect(await screen.findByRole('alert')).toHaveTextContent('too long');
    expect(cancelMatch).not.toHaveBeenCalled();
  });

  it('cancels with the trimmed reason', async () => {
    renderDialog();
    fireEvent.change(screen.getByTestId('season-cancel-reason'), {
      target: { value: '  Server outage  ' },
    });
    confirm();
    await waitFor(() =>
      expect(cancelMatch).toHaveBeenCalledWith(7, 40, {
        reason: 'Server outage',
      }),
    );
  });
});
