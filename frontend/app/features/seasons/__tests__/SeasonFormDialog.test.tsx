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
import { createSeason, updateSeason } from '../api';
import {
  SeasonFormDialog,
  type SeasonFormMode,
} from '../components/SeasonFormDialog';
import { seasonDetail } from './fixtures';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('../api', () => ({
  createSeason: vi.fn(),
  updateSeason: vi.fn(),
  getSeasonTemplates: vi.fn().mockResolvedValue([]),
  getSeasonNotificationOptions: vi.fn().mockRejectedValue(new Error('off')),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;
Element.prototype.scrollIntoView ??= vi.fn();

const CREATE: SeasonFormMode = {
  kind: 'create',
  leagueId: 3,
  leagueTimezone: 'America/New_York',
};

function renderForm(mode: SeasonFormMode, onSaved = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <SeasonFormDialog
        open
        onOpenChange={vi.fn()}
        mode={mode}
        onSaved={onSaved}
      />
    </QueryClientProvider>,
  );
  return onSaved;
}

function change(testId: string, value: string) {
  fireEvent.change(screen.getByTestId(testId), { target: { value } });
}

async function submit() {
  const button = screen.getByTestId('season-form-submit');
  await waitFor(() => expect(button).toBeEnabled());
  fireEvent.click(button);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(createSeason).mockResolvedValue(seasonDetail({ pk: 9 }));
  vi.mocked(updateSeason).mockResolvedValue(seasonDetail());
});
afterEach(cleanup);

describe('SeasonFormDialog', () => {
  it('converts a datetime-local value in the league timezone to an instant', async () => {
    const onSaved = renderForm(CREATE);
    change('season-form-season_starts_at', '2027-01-10T19:00');
    await submit();
    await waitFor(() => expect(createSeason).toHaveBeenCalled());
    const [leagueId, body] = vi.mocked(createSeason).mock.calls[0];
    expect(leagueId).toBe(3);
    expect(Date.parse(body.season_starts_at!)).toBe(
      Date.parse('2027-01-11T00:00:00Z'),
    );
    expect(body.registration_opens_at).toBeNull();
    expect(body.timezone).toBe('America/New_York');
    expect(body.match_time).toBe('19:00:00');
    await waitFor(() =>
      expect(onSaved).toHaveBeenCalledWith(expect.objectContaining({ pk: 9 })),
    );
  });

  it('names the timezone under every date field', () => {
    renderForm(CREATE);
    for (const f of [
      'registration_opens_at',
      'registration_closes_at',
      'roster_lock_at',
      'season_starts_at',
    ]) {
      expect(screen.getByTestId(`season-form-${f}-tz`)).toHaveTextContent(
        'America/New York',
      );
    }
  });

  it('falls back to UTC for an invalid league timezone', () => {
    renderForm({ ...CREATE, leagueTimezone: 'Not/AZone' });
    expect(
      screen.getByTestId('season-form-season_starts_at-tz'),
    ).toHaveTextContent('In UTC');
  });

  it('requires the roster sizes and the match time', async () => {
    renderForm(CREATE);
    change('season-form-roster_min', '');
    change('season-form-match_time', '');
    await submit();
    expect(
      await screen.findByText('Roster minimum is required'),
    ).toBeInTheDocument();
    expect(screen.getByText('Match time is required')).toBeInTheDocument();
    expect(createSeason).not.toHaveBeenCalled();
  });

  it('refuses a roster minimum above the maximum', async () => {
    renderForm(CREATE);
    change('season-form-roster_min', '8');
    await submit();
    expect(
      await screen.findByText('Roster maximum must be at least the minimum'),
    ).toBeInTheDocument();
  });

  it('shows the max-length error for a long name', async () => {
    renderForm(CREATE);
    change('season-form-name', 'x'.repeat(101));
    await submit();
    expect(
      await screen.findByText('Name must be at most 100 characters'),
    ).toBeInTheDocument();
    expect(createSeason).not.toHaveBeenCalled();
  });

  it('requires swiss rounds for a Swiss season', async () => {
    renderForm({
      kind: 'edit',
      season: seasonDetail({
        status: 'draft',
        format: 'swiss',
        swiss_rounds: null,
      }),
    });
    await submit();
    expect(
      await screen.findByText('Swiss seasons need a number of rounds'),
    ).toBeInTheDocument();
    expect(updateSeason).not.toHaveBeenCalled();
  });

  it('pre-fills from the stored UTC value in the season timezone and sends only changes', async () => {
    renderForm({
      kind: 'edit',
      season: seasonDetail({
        status: 'draft',
        season_starts_at: '2026-12-01T00:00:00Z',
        timezone: 'America/New_York',
      }),
    });
    expect(screen.getByTestId('season-form-season_starts_at')).toHaveValue(
      '2026-11-30T19:00',
    );
    change('season-form-name', 'Winter');
    await submit();
    await waitFor(() => expect(updateSeason).toHaveBeenCalled());
    expect(vi.mocked(updateSeason).mock.calls[0]).toEqual([
      7,
      { name: 'Winter' },
    ]);
  });

  it('leaves every field editable on a draft', () => {
    renderForm({ kind: 'edit', season: seasonDetail({ status: 'draft' }) });
    expect(screen.getByTestId('season-form-roster_min')).toBeEnabled();
    expect(screen.getByTestId('season-form-format')).toBeEnabled();
  });

  it('renders the form pickers with the brand select trigger', () => {
    renderForm({ kind: 'edit', season: seasonDetail({ status: 'draft' }) });
    expect(screen.getByTestId('season-form-format')).toHaveClass(
      'bg-brand-control',
    );
    expect(screen.getByTestId('season-form-timezone')).toHaveClass(
      'bg-brand-control',
    );
  });

  it('locks the format during registration once teams are approved', () => {
    renderForm({
      kind: 'edit',
      season: seasonDetail({ status: 'registration_open', team_count: 1 }),
    });
    expect(screen.getByTestId('season-form-format')).toBeDisabled();
    expect(
      screen.getByText('Locked once a team has been approved.'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('season-form-roster_min')).toBeEnabled();
  });

  it('only lets the playoff size be lowered once registration closes', () => {
    renderForm({
      kind: 'edit',
      season: seasonDetail({ status: 'registration_closed', playoff_size: 4 }),
    });
    expect(screen.getByTestId('season-form-roster_min')).toBeDisabled();
    expect(screen.getByTestId('season-form-format')).toBeDisabled();
    expect(screen.getByTestId('season-form-match_time')).toBeDisabled();
    expect(
      screen.getAllByText(
        'Fixed once registration closes; only the playoff size can be lowered.',
      ).length,
    ).toBeGreaterThan(0);
    expect(screen.getByTestId('season-form-playoff_size')).toBeEnabled();
    expect(screen.getByText('Can only be lowered now.')).toBeInTheDocument();
    expect(screen.getByTestId('season-form-name')).toBeEnabled();
    expect(screen.getByTestId('season-form-season_starts_at')).toBeEnabled();
  });

  it('locks every config field once playoffs start', () => {
    renderForm({ kind: 'edit', season: seasonDetail({ status: 'playoffs' }) });
    expect(screen.getByTestId('season-form-playoff_size')).toBeDisabled();
    expect(screen.getByTestId('season-form-roster_max')).toBeDisabled();
  });

  it('submits blank MMR caps as null', async () => {
    renderForm(CREATE);
    expect(screen.getByLabelText('Team MMR total cap')).toHaveValue(null);
    expect(screen.getByLabelText('Maximum player MMR')).toHaveValue(null);
    await submit();
    await waitFor(() => expect(createSeason).toHaveBeenCalled());
    const [, body] = vi.mocked(createSeason).mock.calls[0];
    expect(body.team_mmr_total_cap).toBeNull();
    expect(body.player_mmr_cap).toBeNull();
  });

  it('accepts independent MMR caps with no cross-field rule', async () => {
    renderForm(CREATE);
    change('season-form-team_mmr_total_cap', '5000');
    change('season-form-player_mmr_cap', '6500');
    await submit();
    await waitFor(() => expect(createSeason).toHaveBeenCalled());
    const [, body] = vi.mocked(createSeason).mock.calls[0];
    expect(body.team_mmr_total_cap).toBe(5000);
    expect(body.player_mmr_cap).toBe(6500);
  });

  it('refuses MMR caps above their bounds', async () => {
    renderForm(CREATE);
    change('season-form-team_mmr_total_cap', '500001');
    change('season-form-player_mmr_cap', '20001');
    await submit();
    expect(
      await screen.findByText(
        'Team MMR total cap must be between 1 and 500000',
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText('Maximum player MMR must be between 1 and 20000'),
    ).toBeInTheDocument();
    expect(createSeason).not.toHaveBeenCalled();
  });

  it('locks both MMR caps once registration closes', () => {
    renderForm({
      kind: 'edit',
      season: seasonDetail({ status: 'registration_closed' }),
    });
    expect(screen.getByTestId('season-form-team_mmr_total_cap')).toBeDisabled();
    expect(screen.getByTestId('season-form-player_mmr_cap')).toBeDisabled();
  });

  it('toasts the server error code', async () => {
    vi.mocked(createSeason).mockRejectedValue({
      response: { data: { detail: 'Bad dates.', code: 'invalid_dates' } },
    });
    renderForm(CREATE);
    await submit();
    await waitFor(() =>
      expect(toastError).toHaveBeenCalledWith('Bad dates. (invalid_dates)'),
    );
  });
});
