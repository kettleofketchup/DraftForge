// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setViewportWidth } from '~/components/ui/data-table/__tests__/viewport';
import { SeasonTeamsTable } from '../components/SeasonTeamsTable';
import { DEFAULT_SEASON_TEAM_COLUMNS } from '../components/seasonTeamColumns';
import { member, seasonTeam } from './fixtures';

function headers(): string[] {
  return screen
    .getAllByRole('columnheader')
    .map((h) => h.textContent?.trim() ?? '');
}

afterEach(cleanup);

describe('SeasonTeamsTable', () => {
  it('shows the default columns, without Avg MMR when the payload has none', () => {
    render(
      <SeasonTeamsTable
        teams={[seasonTeam(1)]}
        divisionNames={{ 11: 'Main' }}
      />,
    );
    expect(DEFAULT_SEASON_TEAM_COLUMNS).toContain('average_mmr');
    expect(headers()).toEqual([
      'Team',
      'Captain',
      'Players',
      'Division',
      'Status',
    ]);
  });

  it('shows Avg MMR when the payload carries it', () => {
    render(<SeasonTeamsTable teams={[seasonTeam(1, { average_mmr: 3500 })]} />);
    expect(headers()).toContain('Avg MMR');
    expect(screen.getByTestId('season-team-row-1')).toHaveTextContent('3500');
  });

  it('honours a custom column list and test-id prefix', () => {
    render(
      <SeasonTeamsTable
        teams={[seasonTeam(1)]}
        columns={['team', 'status']}
        testIdPrefix="t"
      />,
    );
    expect(headers()).toEqual(['Team', 'Status']);
    expect(screen.getByTestId('t-table')).toBeInTheDocument();
    expect(screen.getByTestId('t-row-1')).toBeInTheDocument();
  });

  it('stacks captain, players and status on phones', () => {
    render(<SeasonTeamsTable teams={[seasonTeam(1)]} />);
    expect(screen.getByTestId('season-team-mobile-1')).toHaveTextContent(
      'user10 · 2 players · Approved',
    );
  });

  it('renders the team status pill with the brand tone', () => {
    render(<SeasonTeamsTable teams={[seasonTeam(1, { status: 'pending' })]} />);
    expect(
      within(screen.getByTestId('season-team-row-1')).getByText('Pending'),
    ).toHaveClass('text-warning');
  });

  it('shows the empty message', () => {
    render(<SeasonTeamsTable teams={[]} />);
    expect(screen.getByText('No teams yet.')).toBeInTheDocument();
  });

  it('opens the roster dialog on row click', async () => {
    render(<SeasonTeamsTable teams={[seasonTeam(1)]} />);
    fireEvent.click(screen.getByTestId('season-team-row-1'));
    const dialog = await screen.findByTestId('season-team-roster-dialog');
    expect(dialog).toHaveTextContent('user10');
    expect(dialog).toHaveTextContent('Captain');
  });

  it('says the roster is private when members is null', async () => {
    render(<SeasonTeamsTable teams={[seasonTeam(1, { members: null })]} />);
    expect(screen.getByTestId('season-team-mobile-1')).toHaveTextContent(
      'Roster private',
    );
    fireEvent.click(screen.getByTestId('season-team-row-1'));
    expect(await screen.findByText('Roster is private')).toBeInTheDocument();
  });

  it('shows Deleted user for a null user', async () => {
    render(
      <SeasonTeamsTable
        teams={[
          seasonTeam(1, { captain: null, members: [member(null), member(5)] }),
        ]}
      />,
    );
    expect(screen.getByTestId('season-team-row-1')).toHaveTextContent(
      'Deleted user',
    );
    fireEvent.click(screen.getByTestId('season-team-row-1'));
    expect(
      await screen.findByTestId('season-roster-member-deleted'),
    ).toHaveTextContent('Deleted user');
  });

  it('renders row actions that do not fire the row click', () => {
    const restore = setViewportWidth(1024);
    try {
      const onSelect = vi.fn();
      render(
        <SeasonTeamsTable
          teams={[seasonTeam(1), seasonTeam(2, { status: 'pending' })]}
          actions={[
            {
              key: 'approve',
              label: 'Approve',
              onSelect,
              visible: (t) => t.status === 'pending',
            },
          ]}
        />,
      );
      expect(screen.queryByTestId('season-team-approve-1')).toBeNull();
      fireEvent.click(screen.getByTestId('season-team-approve-2'));
      expect(onSelect).toHaveBeenCalledWith(expect.objectContaining({ pk: 2 }));
      expect(screen.queryByTestId('season-team-roster-dialog')).toBeNull();
    } finally {
      restore();
    }
  });
});
