// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { seasonDetail } from '~/features/seasons/__tests__/fixtures';
import SeasonPage from '../season';

vi.mock('~/components/league', () => ({ useLeague: () => ({ league: null }) }));
vi.mock('~/hooks/usePageNav', () => ({ usePageNav: () => undefined }));
vi.mock('~/features/seasons', () => ({
  useSeason: () => ({
    data: seasonDetail({ league_id: 3 }),
    isLoading: false,
    isError: false,
  }),
  SeasonHeader: () => null,
  SeasonOverviewTab: () => null,
  SeasonTeamsTable: () => null,
  ScheduleTab: () => null,
  StandingsTab: () => null,
  PlayoffBracket: () => null,
  ManageTab: () => null,
}));

afterEach(cleanup);

describe('SeasonPage tabs', () => {
  it('wraps five tabs to three columns below lg and uses flex gap', () => {
    render(
      <MemoryRouter initialEntries={['/leagues/3/seasons/1']}>
        <Routes>
          <Route
            path="/leagues/:leagueId/seasons/:seasonId/:tab?"
            element={<SeasonPage />}
          />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getAllByRole('tab')).toHaveLength(5);
    const list = screen.getByRole('tablist');
    expect(list).toHaveClass('grid-cols-3', 'lg:grid-cols-5', 'md:grid');
    const page = screen.getByTestId('season-page');
    expect(page).toHaveClass('flex', 'flex-col', 'gap-6');
    expect(page).not.toHaveClass('space-y-6');
  });
});
