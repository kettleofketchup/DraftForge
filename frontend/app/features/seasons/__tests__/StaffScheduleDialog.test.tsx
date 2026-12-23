// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { setMatchTime } from '../api';
import { StaffScheduleDialog } from '../components/StaffScheduleDialog';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({ setMatchTime: vi.fn() }));

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(setMatchTime).mockResolvedValue(seasonMatch(40));
});
afterEach(cleanup);

describe('StaffScheduleDialog', () => {
  it('shows the current time in the season timezone with a hint', () => {
    renderWithClient(
      <StaffScheduleDialog
        season={seasonDetail({ timezone: 'America/New_York' })}
        match={seasonMatch(40, { scheduled_at: '2026-12-07T00:00:00Z' })}
        onOpenChange={vi.fn()}
      />,
    );
    expect(screen.getByTestId('season-schedule-at')).toHaveValue(
      '2026-12-06T19:00',
    );
    expect(screen.getByTestId('season-schedule-tz')).toHaveTextContent(
      'America/New_York',
    );
  });

  it('converts the entered time with localToUTC and sends an offset', async () => {
    renderWithClient(
      <StaffScheduleDialog
        season={seasonDetail({ timezone: 'America/New_York' })}
        match={seasonMatch(40)}
        onOpenChange={vi.fn()}
      />,
    );
    fireEvent.change(screen.getByTestId('season-schedule-at'), {
      target: { value: '2026-12-08T20:30' },
    });
    fireEvent.click(screen.getByTestId('season-schedule-submit'));
    await waitFor(() =>
      expect(setMatchTime).toHaveBeenCalledWith(7, 40, {
        scheduled_at: '2026-12-09T01:30:00.000Z',
      }),
    );
    const sent = vi.mocked(setMatchTime).mock.calls[0][2].scheduled_at;
    expect(sent).toMatch(/(Z|[+-]\d{2}:\d{2})$/);
  });
});
