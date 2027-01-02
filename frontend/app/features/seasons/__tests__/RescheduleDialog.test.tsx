// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { proposeReschedule } from '../api';
import {
  RescheduleDialog,
  rescheduleWindow,
} from '../components/RescheduleDialog';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({ proposeReschedule: vi.fn() }));

const season = seasonDetail({
  timezone: 'America/New_York',
  reschedule_window_days: 3,
});
const match = seasonMatch(40, {
  scheduled_at: '2026-12-07T00:00:00Z',
  default_slot_at: '2026-12-07T00:00:00Z',
});

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(proposeReschedule).mockResolvedValue({
    pk: 1,
    match_id: 40,
    proposed_at: '2026-12-08T01:30:00Z',
    proposed_by_team_id: 1,
    status: 'pending',
    created_at: '2026-12-01T00:00:00Z',
    responded_at: null,
  });
});
afterEach(cleanup);

describe('RescheduleDialog', () => {
  it('computes the window around the default slot', () => {
    expect(rescheduleWindow(match, 3)).toEqual({
      from: '2026-12-04T00:00:00.000Z',
      to: '2026-12-10T00:00:00.000Z',
    });
    expect(rescheduleWindow({ default_slot_at: null }, 3)).toBeNull();
  });

  it('shows the allowed window in the league timezone', () => {
    renderWithClient(
      <RescheduleDialog season={season} match={match} onOpenChange={vi.fn()} />,
    );
    const input = screen.getByTestId('season-reschedule-at');
    expect(input).toHaveAttribute('min', '2026-12-03T19:00');
    expect(input).toHaveAttribute('max', '2026-12-09T19:00');
    expect(screen.getByTestId('season-reschedule-window')).toHaveTextContent(
      'Times are in America/New_York',
    );
  });

  it('converts the proposal in the league timezone', async () => {
    renderWithClient(
      <RescheduleDialog season={season} match={match} onOpenChange={vi.fn()} />,
    );
    fireEvent.change(screen.getByTestId('season-reschedule-at'), {
      target: { value: '2026-12-07T20:30' },
    });
    fireEvent.click(screen.getByTestId('season-reschedule-submit'));
    await waitFor(() =>
      expect(proposeReschedule).toHaveBeenCalledWith(7, 40, {
        proposed_at: '2026-12-08T01:30:00.000Z',
      }),
    );
  });
});
