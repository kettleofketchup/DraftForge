// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { transitionSeason } from '../api';
import { LifecycleBar } from '../components/LifecycleBar';
import { allowedTransitions } from '../permissions';
import type { SeasonDetail } from '../schemas';
import { seasonDetail } from './fixtures';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('../api', () => ({ transitionSeason: vi.fn() }));

function renderBar(season: SeasonDetail) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <LifecycleBar season={season} />
    </QueryClientProvider>,
  );
}

function transitionButtons(): string[] {
  return screen
    .queryAllByTestId(/^season-transition-(?!confirm|dialog)/)
    .map((b) =>
      b.getAttribute('data-testid')!.replace('season-transition-', ''),
    );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(transitionSeason).mockResolvedValue(seasonDetail());
});
afterEach(cleanup);

describe('allowedTransitions', () => {
  it('mirrors the server transition table', () => {
    expect(allowedTransitions('draft')).toEqual(['registration_open']);
    expect(allowedTransitions('registration_closed')).toEqual([
      'registration_open',
      'regular_season',
      'cancelled',
    ]);
    expect(allowedTransitions('completed')).toEqual([]);
    expect(allowedTransitions('regular_season', 0)).toEqual([
      'completed',
      'cancelled',
    ]);
    expect(allowedTransitions('regular_season', 4)).toEqual([
      'playoffs',
      'cancelled',
    ]);
  });
});

describe('LifecycleBar', () => {
  it('shows only the allowed transitions', () => {
    renderBar(seasonDetail({ status: 'registration_open' }));
    expect(screen.getByTestId('season-lifecycle-status')).toHaveTextContent(
      'Registration open',
    );
    expect(transitionButtons()).toEqual(['registration_closed', 'cancelled']);
  });

  it('renders the lifecycle pill with the brand tone', () => {
    renderBar(seasonDetail({ status: 'regular_season' }));
    expect(screen.getByTestId('season-lifecycle-status')).toHaveClass(
      'text-primary',
    );
  });

  it('shows no buttons on a terminal season', () => {
    renderBar(seasonDetail({ status: 'cancelled' }));
    expect(transitionButtons()).toEqual([]);
  });

  it('confirms with the side effects before starting the season', async () => {
    renderBar(seasonDetail({ status: 'registration_closed' }));
    fireEvent.click(screen.getByTestId('season-transition-regular_season'));
    expect(
      await screen.findByText(
        /Starts the regular season and generates the schedule/,
      ),
    ).toBeInTheDocument();
    expect(transitionSeason).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('season-transition-confirm'));
    await waitFor(() =>
      expect(transitionSeason).toHaveBeenCalledWith(7, {
        to: 'regular_season',
      }),
    );
  });

  it('shows the server error code in a toast', async () => {
    vi.mocked(transitionSeason).mockRejectedValue({
      response: {
        data: { detail: 'Decide pending teams first.', code: 'teams_pending' },
      },
    });
    renderBar(seasonDetail({ status: 'registration_closed' }));
    fireEvent.click(screen.getByTestId('season-transition-regular_season'));
    fireEvent.click(await screen.findByTestId('season-transition-confirm'));
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith(
        'Decide pending teams first. (teams_pending)',
      ),
    );
  });
});
