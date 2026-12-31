// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createDivision, updateDivision } from '../api';
import { DivisionsSection } from '../components/DivisionsSection';
import type { SeasonDetail } from '../schemas';
import { seasonDetail, seasonTeam } from './fixtures';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  createDivision: vi.fn(),
  updateDivision: vi.fn(),
  assignTeamDivision: vi.fn(),
  deleteDivision: vi.fn(),
}));

class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??=
  ResizeObserverStub as unknown as typeof ResizeObserver;

const TWO_DIVISIONS = [
  {
    pk: 11,
    name: 'Main',
    order: 0,
    is_default: true,
    team_mmr_total_cap: null,
    player_mmr_cap: null,
  },
  {
    pk: 12,
    name: 'Upper',
    order: 1,
    is_default: false,
    team_mmr_total_cap: null,
    player_mmr_cap: null,
  },
];

function renderSection(season: SeasonDetail) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <DivisionsSection
        season={season}
        teams={[seasonTeam(1), seasonTeam(2, { status: 'rejected' })]}
      />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(createDivision).mockResolvedValue(TWO_DIVISIONS[1]);
  vi.mocked(updateDivision).mockResolvedValue(TWO_DIVISIONS[0]);
});
afterEach(cleanup);

describe('DivisionsSection', () => {
  it('adds a division before the schedule exists', async () => {
    renderSection(seasonDetail({ status: 'registration_open' }));
    fireEvent.click(screen.getByTestId('season-division-add'));
    fireEvent.change(await screen.findByTestId('season-division-name'), {
      target: { value: 'Upper' },
    });
    fireEvent.click(screen.getByTestId('season-division-submit'));
    await waitFor(() =>
      expect(createDivision).toHaveBeenCalledWith(7, {
        name: 'Upper',
        order: null,
        team_mmr_total_cap: null,
        player_mmr_cap: null,
      }),
    );
  });

  it('renders the default division pill in the muted tone', () => {
    renderSection(seasonDetail({ status: 'draft' }));
    expect(
      within(screen.getByTestId('season-division-11')).getByText('Default'),
    ).toHaveClass('text-muted-foreground');
  });

  it('renames a division and refuses an empty name', async () => {
    renderSection(seasonDetail({ status: 'draft' }));
    fireEvent.click(screen.getByTestId('division-edit-11'));
    const input = await screen.findByTestId('season-division-name');
    expect(input).toHaveValue('Main');
    fireEvent.change(input, { target: { value: ' ' } });
    fireEvent.click(screen.getByTestId('season-division-submit'));
    expect(await screen.findByText('Name is required')).toBeInTheDocument();
    fireEvent.change(input, { target: { value: 'Lower' } });
    fireEvent.click(screen.getByTestId('season-division-submit'));
    await waitFor(() =>
      expect(updateDivision).toHaveBeenCalledWith(7, 11, { name: 'Lower' }),
    );
  });

  it('lists only live teams for assignment when there are several divisions', () => {
    renderSection(
      seasonDetail({ status: 'registration_open', divisions: TWO_DIVISIONS }),
    );
    expect(screen.getByTestId('season-division-assign-1')).toBeEnabled();
    expect(screen.queryByTestId('season-division-assign-2')).toBeNull();
  });

  it('renders the division picker with the brand select trigger', () => {
    renderSection(
      seasonDetail({ status: 'registration_open', divisions: TWO_DIVISIONS }),
    );
    expect(screen.getByTestId('season-division-assign-1')).toHaveClass(
      'from-selection/20',
    );
  });

  it('disables add, rename and assign once the schedule exists', () => {
    renderSection(
      seasonDetail({ status: 'regular_season', divisions: TWO_DIVISIONS }),
    );
    expect(screen.getByTestId('season-division-add')).toBeDisabled();
    expect(screen.getByTestId('division-edit-11')).toBeDisabled();
    expect(screen.getByTestId('season-division-assign-1')).toBeDisabled();
    expect(
      screen.getByText('Divisions are fixed once the schedule exists.'),
    ).toBeInTheDocument();
  });

  it('edits both caps with the inherited season value as placeholder', async () => {
    renderSection(
      seasonDetail({
        status: 'registration_open',
        team_mmr_total_cap: 25000,
        player_mmr_cap: null,
      }),
    );
    fireEvent.click(screen.getByTestId('division-edit-11'));
    const total = await screen.findByTestId('division-form-team_mmr_total_cap');
    const player = screen.getByTestId('division-form-player_mmr_cap');
    expect(screen.getByText('Edit division')).toBeInTheDocument();
    expect(total).toHaveAttribute('placeholder', 'Season: 25000');
    expect(player).toHaveAttribute('placeholder', 'Season: no cap');
    expect(total).toBeEnabled();
    fireEvent.change(total, { target: { value: '24000' } });
    fireEvent.click(screen.getByTestId('season-division-submit'));
    await waitFor(() =>
      expect(updateDivision).toHaveBeenCalledWith(7, 11, {
        team_mmr_total_cap: 24000,
      }),
    );
  });

  it('sends null when an override is cleared', async () => {
    renderSection(
      seasonDetail({
        status: 'draft',
        divisions: [
          {
            ...TWO_DIVISIONS[0],
            team_mmr_total_cap: 24000,
            player_mmr_cap: 6000,
          },
        ],
      }),
    );
    fireEvent.click(screen.getByTestId('division-edit-11'));
    const total = await screen.findByTestId('division-form-team_mmr_total_cap');
    expect(total).toHaveValue(24000);
    fireEvent.change(total, { target: { value: '' } });
    fireEvent.change(screen.getByTestId('division-form-player_mmr_cap'), {
      target: { value: '6500' },
    });
    fireEvent.click(screen.getByTestId('season-division-submit'));
    await waitFor(() =>
      expect(updateDivision).toHaveBeenCalledWith(7, 11, {
        team_mmr_total_cap: null,
        player_mmr_cap: 6500,
      }),
    );
  });

  it('refuses a cap outside the bounds', async () => {
    renderSection(seasonDetail({ status: 'draft' }));
    fireEvent.click(screen.getByTestId('division-edit-11'));
    fireEvent.change(
      await screen.findByTestId('division-form-player_mmr_cap'),
      { target: { value: '20001' } },
    );
    fireEvent.click(screen.getByTestId('season-division-submit'));
    expect(
      await screen.findByText('Maximum player MMR must be between 1 and 20000'),
    ).toBeInTheDocument();
    expect(updateDivision).not.toHaveBeenCalled();
  });

  it('locks the caps but keeps rename once registration closes', async () => {
    renderSection(seasonDetail({ status: 'registration_closed' }));
    fireEvent.click(screen.getByTestId('division-edit-11'));
    const total = await screen.findByTestId('division-form-team_mmr_total_cap');
    expect(total).toBeDisabled();
    expect(screen.getByTestId('division-form-player_mmr_cap')).toBeDisabled();
    expect(
      screen.getByText('Division caps are fixed once registration closes.'),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByTestId('season-division-name'), {
      target: { value: 'Lower' },
    });
    fireEvent.click(screen.getByTestId('season-division-submit'));
    await waitFor(() =>
      expect(updateDivision).toHaveBeenCalledWith(7, 11, { name: 'Lower' }),
    );
  });

  it('summarises overrides on the division card', () => {
    renderSection(
      seasonDetail({
        status: 'draft',
        team_mmr_total_cap: 25000,
        player_mmr_cap: 6500,
        divisions: [
          { ...TWO_DIVISIONS[0], team_mmr_total_cap: 24000 },
          TWO_DIVISIONS[1],
        ],
      }),
    );
    expect(screen.getByTestId('season-division-caps-11')).toHaveTextContent(
      'Total cap 24000 · Player cap inherited (6500)',
    );
    expect(screen.queryByTestId('season-division-caps-12')).toBeNull();
  });
});
