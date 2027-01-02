// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getLeagueSeasons } from '../api';
import { SeasonsTab } from '../components/SeasonsTab';
import { SeasonListOutSchema, type SeasonListOut } from '../schemas';
import { seasonList, seasonListItem, teamSlim } from './fixtures';

vi.mock('../api', () => ({
  getLeagueSeasons: vi.fn(),
  getSeasonTemplates: vi.fn().mockResolvedValue([]),
}));

function renderTab(body: SeasonListOut) {
  vi.mocked(getLeagueSeasons).mockResolvedValue(
    SeasonListOutSchema.parse(body),
  );
  return mount();
}

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <SeasonsTab leagueId={3} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(cleanup);

describe('SeasonsTab', () => {
  it('renders a row per season with its status badge and summary', async () => {
    renderTab(
      seasonList([
        seasonListItem({ pk: 7 }),
        seasonListItem({
          pk: 6,
          number: 1,
          name: 'Season 1',
          status: 'completed',
          champion: teamSlim(9, { name: 'Ancient Apparitions' }),
        }),
      ]),
    );
    expect(await screen.findByTestId('season-row-status-7')).toHaveTextContent(
      'Regular season',
    );
    expect(screen.getByTestId('season-row-7')).toHaveTextContent('Week 2 of 5');
    expect(screen.getByTestId('season-row-6')).toHaveTextContent(
      'Champion: Ancient Apparitions',
    );
    expect(screen.getByTestId('season-row-view-7')).toHaveAttribute(
      'href',
      '/leagues/3/seasons/7',
    );
  });

  it('shows the empty state', async () => {
    renderTab(seasonList([]));
    expect(await screen.findByText('No seasons yet.')).toBeInTheDocument();
  });

  it('shows New season only when the envelope allows managing', async () => {
    renderTab(seasonList([seasonListItem()], true));
    await screen.findByTestId('season-row-7');
    expect(
      screen.getByRole('button', { name: /new season/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId('season-templates')).toHaveTextContent(
      'Templates',
    );
  });

  it('hides New season from viewers who cannot manage', async () => {
    renderTab(seasonList([seasonListItem()], false));
    await screen.findByTestId('season-row-7');
    expect(screen.queryByRole('button', { name: /new season/i })).toBeNull();
    expect(screen.queryByTestId('season-templates')).toBeNull();
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('shows Register team on rows the viewer may register for, and no Manage control', async () => {
    renderTab(
      seasonList(
        [
          seasonListItem({
            status: 'registration_open',
            viewer_can_register: true,
          }),
        ],
        true,
      ),
    );
    await screen.findByTestId('season-row-7');
    expect(
      screen.getByRole('button', { name: /register team/i }),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /manage/i })).toBeNull();
    expect(screen.queryByRole('link', { name: /manage/i })).toBeNull();
  });

  it('shows an accessible spinner while loading', () => {
    vi.mocked(getLeagueSeasons).mockReturnValue(new Promise(() => {}));
    mount();
    expect(screen.getByRole('status', { name: 'Loading' })).toBeInTheDocument();
  });

  it('announces a load failure in the error tone', async () => {
    vi.mocked(getLeagueSeasons).mockRejectedValue(new Error('boom'));
    mount();
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Could not load seasons.');
    expect(alert).toHaveClass('text-error');
  });
});
