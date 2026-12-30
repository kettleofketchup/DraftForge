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
  { pk: 11, name: 'Main', order: 0, is_default: true, mmr_cap: null },
  { pk: 12, name: 'Upper', order: 1, is_default: false, mmr_cap: null },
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
        mmr_cap: null,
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
    fireEvent.click(screen.getByTestId('season-division-rename-11'));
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
    expect(screen.getByTestId('season-division-rename-11')).toBeDisabled();
    expect(screen.getByTestId('season-division-assign-1')).toBeDisabled();
    expect(
      screen.getByText('Divisions are fixed once the schedule exists.'),
    ).toBeInTheDocument();
  });
});
