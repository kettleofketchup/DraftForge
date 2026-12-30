// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { getEligibleUsers, getSeason } from '../api';
import { SeasonListRow } from '../components/SeasonListRow';
import type { SeasonListItem } from '../schemas';
import { seasonDetail, seasonListItem } from './fixtures';

vi.mock('../api', () => ({ getSeason: vi.fn(), getEligibleUsers: vi.fn() }));

function renderRow(season: SeasonListItem) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <SeasonListRow leagueId={3} season={season} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 5 } as never });
  vi.mocked(getSeason).mockResolvedValue(seasonDetail());
  vi.mocked(getEligibleUsers).mockResolvedValue({
    mode: 'search',
    results: [],
  });
});
afterEach(cleanup);

describe('SeasonListRow', () => {
  it('offers Register team only when the list item allows it', () => {
    renderRow(
      seasonListItem({
        status: 'registration_open',
        viewer_can_register: true,
      }),
    );
    expect(
      screen.getByRole('button', { name: /register team/i }),
    ).toBeInTheDocument();
  });

  it('hides Register team when the viewer cannot register', () => {
    renderRow(
      seasonListItem({
        status: 'registration_open',
        viewer_can_register: false,
      }),
    );
    expect(screen.queryByRole('button', { name: /register team/i })).toBeNull();
    expect(screen.getByTestId('season-row-view-7')).toBeInTheDocument();
  });

  it('renders the lifecycle pill with the brand tone', () => {
    renderRow(seasonListItem({ status: 'registration_open' }));
    const pill = screen.getByTestId('season-row-status-7');
    expect(pill).toHaveTextContent('Registration open');
    expect(pill).toHaveClass('text-success');
  });

  it('opens the registration dialog', async () => {
    renderRow(
      seasonListItem({
        status: 'registration_open',
        viewer_can_register: true,
      }),
    );
    fireEvent.click(screen.getByTestId('season-row-register-7'));
    expect(
      await screen.findByTestId('season-register-dialog'),
    ).toBeInTheDocument();
    expect(getSeason).toHaveBeenCalled();
  });
});
