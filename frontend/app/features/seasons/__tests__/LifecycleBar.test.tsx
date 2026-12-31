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
import { LifecycleBar, transitionButton } from '../components/LifecycleBar';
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

describe('transitionButton', () => {
  it('makes forward steps primary, backward secondary, cancel destructive', () => {
    expect(transitionButton('registration_closed', 'registration_open')).toBe(
      'secondary',
    );
    expect(transitionButton('registration_closed', 'regular_season')).toBe(
      'primary',
    );
    expect(transitionButton('registration_open', 'cancelled')).toBe(
      'destructive',
    );
    expect(transitionButton('regular_season', 'completed')).toBe('primary');
    expect(transitionButton('registration_open', 'draft')).toBe('secondary');
  });
});

describe('LifecycleBar button kinds', () => {
  it('reopening registration is secondary when closed', () => {
    renderBar(seasonDetail({ status: 'registration_closed' }));
    expect(
      screen.getByTestId('season-transition-registration_open').className,
    ).toContain('bg-brand-secondary');
    expect(
      screen.getByTestId('season-transition-regular_season').className,
    ).toContain('--brand-gradient');
    expect(
      screen.getByTestId('season-transition-cancelled').className,
    ).toContain('bg-brand-error-action');
  });

  it.each([
    [0, 'completed', 'playoffs'],
    [4, 'playoffs', 'completed'],
  ] as const)(
    'regular season with playoff_size %i: %s primary, cancel destructive',
    (playoffSize, forward, absent) => {
      renderBar(
        seasonDetail({ status: 'regular_season', playoff_size: playoffSize }),
      );
      expect(
        screen.getByTestId(`season-transition-${forward}`).className,
      ).toContain('--brand-gradient');
      expect(
        screen.getByTestId('season-transition-cancelled').className,
      ).toContain('bg-brand-error-action');
      expect(
        screen.queryByTestId(`season-transition-${absent}`),
      ).not.toBeInTheDocument();
      for (const b of screen.queryAllByTestId(
        /^season-transition-(?!confirm|dialog)/,
      )) {
        expect(b.className).not.toContain('bg-brand-secondary');
      }
    },
  );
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
