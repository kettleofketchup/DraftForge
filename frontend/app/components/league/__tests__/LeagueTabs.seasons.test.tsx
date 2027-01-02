// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useLeagueStore } from '~/store/leagueStore';
import { LeagueTabs } from '../LeagueTabs';
import type { LeagueType } from '../schemas';

vi.mock('../tabs/InfoTab', () => ({ InfoTab: () => null }));
vi.mock('../tabs/MatchesTab', () => ({ MatchesTab: () => null }));
vi.mock('../tabs/TournamentsTab', () => ({ TournamentsTab: () => null }));
vi.mock('../tabs/UsersTab', () => ({ UsersTab: () => null }));
vi.mock('../tabs/LobbyBotsTab', () => ({ LobbyBotsTab: () => null }));
vi.mock('~/features/mmr-requests', () => ({
  MmrRequestsTab: () => null,
  useMmrPendingCount: () => ({ data: undefined }),
}));
vi.mock('~/features/seasons', () => ({
  SeasonsTab: ({ leagueId }: { leagueId: number }) => (
    <div data-testid="seasons-tab-stub" data-league={leagueId} />
  ),
}));

const renderTabs = (seasonsEnabled: boolean, admin: boolean, tab = 'info') =>
  render(
    <LeagueTabs
      league={
        {
          pk: 5,
          name: 'L',
          users_count: 9,
          seasons_enabled: seasonsEnabled,
        } as LeagueType
      }
      tournaments={[]}
      activeTab={tab}
      onTabChange={vi.fn()}
      canViewMembers={admin}
      memberAccessSettled
      canReviewMmr={admin}
      canManageLobbyBots={admin}
      lobbyBotsAccessSettled
    />,
  );

beforeEach(() => {
  useLeagueStore.setState({
    leagueUserPks: [],
    leagueUsersLoading: false,
    leagueUsersLeagueId: null,
  });
});

afterEach(cleanup);

describe('LeagueTabs seasons tab', () => {
  it('shows seven tabs to an admin when seasons are enabled', () => {
    renderTabs(true, true);
    expect(screen.getAllByRole('tab')).toHaveLength(7);
    expect(screen.getByRole('tablist').className).toContain(
      'grid-cols-4 lg:grid-cols-7',
    );
    expect(screen.getByTestId('league-tab-seasons')).toHaveTextContent(
      'Seasons',
    );
  });

  it('shows the tab to the public when enabled', () => {
    renderTabs(true, false);
    expect(screen.getAllByRole('tab')).toHaveLength(4);
    expect(screen.getByTestId('league-tab-seasons')).toBeInTheDocument();
  });

  it('hides the tab when seasons are disabled, for admins too', () => {
    renderTabs(false, true);
    expect(screen.getAllByRole('tab')).toHaveLength(6);
    expect(screen.queryByTestId('league-tab-seasons')).toBeNull();
  });

  it('sizes tab icons with size-4 and hides them from assistive tech', () => {
    renderTabs(true, true);
    for (const id of ['league-tab-users', 'league-tab-mmr-requests']) {
      const icon = screen.getByTestId(id).querySelector('svg');
      expect(icon).toHaveClass('size-4');
      expect(icon).toHaveAttribute('aria-hidden', 'true');
    }
  });

  it('renders the seasons panel on the active tab', () => {
    renderTabs(true, false, 'seasons');
    expect(
      screen.getByTestId('seasons-tab-stub').getAttribute('data-league'),
    ).toBe('5');
  });
});
