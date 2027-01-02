// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { TournamentType } from '~/components/tournament/types';
import { usePageNavStore } from '~/store/pageNavStore';
import { useTournamentStore } from '~/store/tournamentStore';
import { useUserStore } from '~/store/userStore';
import TournamentTabs from './TournamentTabs';

const access = vi.hoisted(() => ({
  current: { allowed: false, pending: false },
  ids: [] as Array<number | null | undefined>,
}));
vi.mock('~/features/discord-team-channels/access', () => ({
  useTournamentDiscordAccess: (id: number | null | undefined) => {
    access.ids.push(id);
    return access.current;
  },
}));
vi.mock('./PlayersTab', () => ({ PlayersTab: () => <p>players body</p> }));
vi.mock('./TeamsTab', () => ({ TeamsTab: () => <p>teams body</p> }));
vi.mock('./GamesTab', () => ({ GamesTab: () => <p>bracket body</p> }));
vi.mock('./DiscordTab', () => ({
  DiscordTab: () => <p>discord body</p>,
}));

function Location() {
  return <span data-testid="location">{useLocation().pathname}</span>;
}

function tabsTree(tab: string, pk = 7) {
  return (
    <MemoryRouter initialEntries={[`/tournament/${pk}/${tab}`]}>
      <Routes>
        <Route
          path="/tournament/:pk/*"
          element={
            <>
              <TournamentTabs />
              <Location />
            </>
          }
        />
      </Routes>
    </MemoryRouter>
  );
}

function renderTabs(tab: string, pk?: number) {
  useTournamentStore.setState({ activeTab: tab });
  return render(tabsTree(tab, pk));
}

beforeEach(() => {
  access.current = { allowed: false, pending: false };
  access.ids.length = 0;
  useUserStore.setState({
    tournament: {
      pk: 7,
      users: [],
      teams: [],
      games: [],
    } as unknown as TournamentType,
  });
});
afterEach(cleanup);

describe('TournamentTabs Discord tab', () => {
  it('shows the Discord tab after Bracket for channel managers', () => {
    access.current = { allowed: true, pending: false };
    renderTabs('players');
    const tabs = screen
      .getByTestId('tournamentTabsList')
      .querySelectorAll('[role="tab"]');
    expect(Array.from(tabs, (t) => t.getAttribute('data-testid'))).toEqual([
      'playersTab',
      'teamsTab',
      'bracketTab',
      'discordTab',
    ]);
    expect(access.ids).toContain(7);
    expect(usePageNavStore.getState().options?.map((o) => o.value)).toEqual([
      'players',
      'teams',
      'bracket',
      'discord',
    ]);
  });

  it('renders the Discord content on /discord for managers', () => {
    access.current = { allowed: true, pending: false };
    renderTabs('discord');
    expect(screen.getByTestId('discordTabContent')).toHaveTextContent(
      'discord body',
    );
    expect(screen.getByTestId('location')).toHaveTextContent(
      '/tournament/7/discord',
    );
  });

  it.each([
    ['denied', { allowed: false, pending: false }],
    ['loading', { allowed: false, pending: true }],
  ])('hides the Discord tab while access is %s', (_label, state) => {
    access.current = state;
    renderTabs('players');
    expect(screen.queryByTestId('discordTab')).toBeNull();
    expect(
      usePageNavStore.getState().options?.map((o) => o.value),
    ).not.toContain('discord');
  });

  it('falls back to the default tab when a viewer without access opens /discord', async () => {
    renderTabs('discord');
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent(
        '/tournament/7/players',
      ),
    );
    expect(screen.queryByTestId('discordTabContent')).toBeNull();
    expect(screen.getByTestId('playersTabContent')).toHaveTextContent(
      'players body',
    );
  });

  it('waits for access before falling back from /discord', () => {
    access.current = { allowed: false, pending: true };
    renderTabs('discord');
    expect(screen.getByTestId('location')).toHaveTextContent(
      '/tournament/7/discord',
    );
    expect(screen.queryByTestId('discordTabContent')).toBeNull();
  });

  it.each([
    ['shows the content', { allowed: true, pending: false }, '/discord'],
    ['falls back', { allowed: false, pending: false }, '/players'],
  ])(
    'stays on /discord while pending, then %s once access resolves',
    async (_label, resolved, path) => {
      access.current = { allowed: false, pending: true };
      const { rerender } = renderTabs('discord');
      expect(screen.getByTestId('location')).toHaveTextContent(
        '/tournament/7/discord',
      );
      expect(screen.queryByTestId('discordTab')).toBeNull();
      access.current = resolved;
      rerender(tabsTree('discord'));
      await waitFor(() =>
        expect(screen.getByTestId('location')).toHaveTextContent(
          `/tournament/7${path}`,
        ),
      );
      expect(screen.queryByTestId('discordTabContent') !== null).toBe(
        resolved.allowed,
      );
    },
  );
});

describe('TournamentTabs for an inhouse', () => {
  const tabIds = () =>
    Array.from(
      screen.getByTestId('tournamentTabsList').querySelectorAll('[role="tab"]'),
      (t) => t.getAttribute('data-testid'),
    );

  beforeEach(() => {
    useUserStore.setState({
      tournament: {
        pk: 7,
        tournament_type: 'inhouse',
        users: [],
        teams: [],
        games: [],
      } as unknown as TournamentType,
    });
  });

  it('has no Bracket tab, mobile option or content', () => {
    renderTabs('players');
    expect(tabIds()).toEqual(['playersTab', 'teamsTab']);
    expect(usePageNavStore.getState().options?.map((o) => o.value)).toEqual([
      'players',
      'teams',
    ]);
    expect(screen.queryByTestId('bracketTabContent')).toBeNull();
  });

  it('keeps Discord after Teams for channel managers', () => {
    access.current = { allowed: true, pending: false };
    renderTabs('players');
    expect(tabIds()).toEqual(['playersTab', 'teamsTab', 'discordTab']);
  });

  it('redirects /bracket to /players', async () => {
    renderTabs('bracket');
    await waitFor(() =>
      expect(screen.getByTestId('location').textContent).toBe(
        '/tournament/7/players',
      ),
    );
    expect(screen.queryByTestId('bracketTabContent')).toBeNull();
    expect(screen.getByTestId('playersTabContent')).toHaveTextContent(
      'players body',
    );
  });

  it('does not redirect while the store holds a previous inhouse', () => {
    renderTabs('bracket', 8);
    expect(screen.getByTestId('location').textContent).toBe(
      '/tournament/8/bracket',
    );
    expect(screen.getByTestId('bracketTabContent')).toHaveTextContent(
      'bracket body',
    );
  });
});
