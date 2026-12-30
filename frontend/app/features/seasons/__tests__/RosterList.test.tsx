// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { RosterList } from '../components/RosterList';
import type { SeasonTeamOut } from '../schemas';
import { member, seasonTeam } from './fixtures';

afterEach(cleanup);

const STAFF_TEAM = seasonTeam(2, {
  members: [
    member(20, { league_mmr: 5900, is_league_member: true }),
    member(21, { league_mmr: 6900, is_league_member: true }),
    member(22, { league_mmr: null, is_league_member: false }),
    member(23, { league_mmr: 0, is_league_member: true }),
  ],
  team_mmr_total_cap: 25000,
  player_mmr_cap: 6500,
  total_mmr: 23400,
  average_mmr: 4680,
  max_member_mmr: 6900,
  mmr_unknown_count: 2,
});

function renderList(team: SeasonTeamOut) {
  return render(
    <RosterList
      members={team.members}
      captainPk={team.captain?.pk}
      team={team}
    />,
  );
}

describe('RosterList MMR', () => {
  it('shows each member MMR', () => {
    renderList(STAFF_TEAM);
    expect(screen.getByTestId('season-roster-member-20')).toHaveTextContent(
      '5900 MMR',
    );
  });

  it('marks a member above the player cap', () => {
    renderList(STAFF_TEAM);
    expect(screen.getByTestId('roster-member-over-cap-21')).toBeInTheDocument();
    expect(screen.queryByTestId('roster-member-over-cap-20')).toBeNull();
  });

  it('shows the team total, cap and average in the summary', () => {
    renderList(STAFF_TEAM);
    const summary = screen.getByTestId('season-roster-mmr-summary');
    expect(summary).toHaveTextContent('Team MMR 23400 / 25000');
    expect(summary).toHaveTextContent('Avg 4680');
    expect(summary).toHaveTextContent('Player cap 6500');
    expect(summary).toHaveTextContent('Player above cap');
  });

  it('shows how far the team is over the total cap', () => {
    renderList(
      seasonTeam(2, {
        team_mmr_total_cap: 25000,
        total_mmr: 27300,
        average_mmr: 5460,
      }),
    );
    expect(screen.getByTestId('season-roster-mmr-summary')).toHaveTextContent(
      'Over by 2300',
    );
  });

  it('keeps each overage badge with the cap it belongs to', () => {
    renderList(
      seasonTeam(2, {
        team_mmr_total_cap: 25000,
        player_mmr_cap: 6500,
        total_mmr: 27300,
        max_member_mmr: 6400,
      }),
    );
    expect(screen.getByTestId('season-roster-mmr-total')).toHaveTextContent(
      'Team MMR 27300 / 25000Over by 2300',
    );
    expect(
      screen.getByTestId('season-roster-mmr-player'),
    ).not.toHaveTextContent('Over by');
  });

  it('hides aggregate lines the viewer cannot see but keeps the public caps', () => {
    renderList(
      seasonTeam(2, {
        members: [member(20, { league_mmr: null })],
        team_mmr_total_cap: 25000,
        player_mmr_cap: 6500,
      }),
    );
    const summary = screen.getByTestId('season-roster-mmr-summary');
    expect(summary).toHaveTextContent('Team MMR cap 25000');
    expect(summary).toHaveTextContent('Player cap 6500');
    expect(summary).not.toHaveTextContent('Avg');
    expect(summary).not.toHaveTextContent('highest');
    expect(summary).not.toHaveTextContent('no MMR');
  });

  it('renders no summary when there is nothing to show', () => {
    renderList(seasonTeam(2));
    expect(screen.queryByTestId('season-roster-mmr-summary')).toBeNull();
  });

  it('shows staff a No MMR badge and the unknown count', () => {
    renderList(STAFF_TEAM);
    expect(
      screen.getByTestId('season-roster-member-no-mmr-22'),
    ).toHaveTextContent('No MMR');
    expect(
      screen.getByTestId('season-roster-member-no-mmr-23'),
    ).toBeInTheDocument();
    expect(screen.getByTestId('season-roster-mmr-summary')).toHaveTextContent(
      '2 members have no MMR (counted as 0)',
    );
  });

  it('never shows a No MMR badge to non-staff', () => {
    renderList(seasonTeam(2, { members: [member(20, { league_mmr: null })] }));
    expect(screen.queryByTestId('season-roster-member-no-mmr-20')).toBeNull();
  });
});
