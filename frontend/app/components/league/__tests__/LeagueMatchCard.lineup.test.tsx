// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { summary } from '~/features/game-lineups/__tests__/fixtures';
import { LeagueMatchCard } from '../LeagueMatchCard';
import { leagueSideDisplay, leagueWinner } from '../leagueMatchDisplay';
import { LeagueMatchSchema, type LeagueMatchType } from '../schemas';

vi.mock('~/components/player/PlayerPopover', () => ({
  PlayerPopover: ({ children }: { children: ReactNode }) => <>{children}</>,
}));
vi.mock('~/components/bracket/modals/DotaMatchStatsModal', () => ({
  DotaMatchStatsModal: () => null,
}));

const captain = (pk: number, username: string) => ({ pk, username });

function leagueMatch(overrides: Record<string, unknown> = {}): LeagueMatchType {
  return LeagueMatchSchema.parse({
    pk: 41,
    tournament_pk: 5,
    tournament_name: 'Cup',
    round: 1,
    date_played: null,
    radiant_team: 1,
    dire_team: 2,
    radiant_team_name: 'North renamed today',
    dire_team_name: 'South today',
    radiant_captain: captain(9, 'north_today'),
    dire_captain: captain(6, 'south_captain'),
    winning_team: null,
    gameid: null,
    ...overrides,
  });
}

describe('LeagueMatchCard pinned lineup', () => {
  it('shows the recorded side, not a renamed team or new captain', () => {
    const match = leagueMatch({
      winning_team: 1,
      lineup: { ...summary(), winner_side: 'radiant' },
      live_team_ids: { radiant: 1, dire: 2, winning: 1 },
    });
    render(<LeagueMatchCard match={match} />);
    const radiant = screen.getByTestId('league-match-radiant');
    expect(radiant).toHaveTextContent('North corrected');
    expect(radiant).not.toHaveTextContent('north_today');
    expect(screen.queryByText('North renamed today')).toBeNull();
    expect(screen.getByTestId('league-match-dire')).toHaveTextContent(
      'south_captain',
    );
    expect(leagueWinner(match)).toBe('radiant');
  });

  it('keeps an unpinned game live', () => {
    const match = leagueMatch({
      lineup: summary({
        status: 'live_preview',
        version: 0,
        available: false,
        active_revision_id: null,
        kind: null,
        recorded_at: null,
        radiant: null,
        dire: null,
      }),
    });
    render(<LeagueMatchCard match={match} />);
    expect(screen.getByTestId('league-match-radiant')).toHaveTextContent(
      'north_today',
    );
  });

  it('labels a bye and a non-public recorded side distinctly', () => {
    const bye = leagueMatch({
      dire_team: null,
      dire_team_name: null,
      dire_captain: null,
      lineup: summary({
        status: 'no_complete_lineup',
        available: false,
        active_revision_id: null,
        radiant: null,
        dire: null,
      }),
    });
    expect(leagueSideDisplay(bye, 'dire')).toEqual({ mode: 'bye' });
    const hidden = leagueMatch({
      lineup: summary({ available: false, radiant: null, dire: null }),
    });
    expect(leagueSideDisplay(hidden, 'radiant')).toEqual({
      mode: 'unavailable',
    });
  });

  it('marks a game played before lineup history as showing current teams', () => {
    const unknown = leagueMatch({
      lineup: summary({
        status: 'unknown_pre_rollout',
        version: 0,
        available: false,
        active_revision_id: null,
        radiant: null,
        dire: null,
      }),
    });
    const { unmount } = render(<LeagueMatchCard match={unknown} />);
    expect(screen.getByTestId('league-match-current-teams')).toHaveTextContent(
      'Current teams',
    );
    unmount();
    render(<LeagueMatchCard match={leagueMatch({ lineup: summary() })} />);
    expect(screen.queryByTestId('league-match-current-teams')).toBeNull();
  });
});
