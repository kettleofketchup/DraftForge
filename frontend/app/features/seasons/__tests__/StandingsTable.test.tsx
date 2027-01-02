// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { StandingsTable } from '../components/StandingsTable';
import { DEFAULT_STANDINGS_COLUMNS } from '../components/standingsColumns';
import { seasonDetail, standingsRow, teamSlim } from './fixtures';

const rows = [
  standingsRow(1),
  standingsRow(2, { team: teamSlim(2), withdrawn: true, points: 1 }),
];

function headers(): string[] {
  return screen
    .getAllByRole('columnheader')
    .map((h) => h.textContent?.trim() ?? '');
}

afterEach(cleanup);

describe('StandingsTable', () => {
  it('shows the default columns in order, with D for Bo2', () => {
    render(<StandingsTable rows={rows} season={seasonDetail()} />);
    expect(headers()).toEqual([
      '#',
      'Team',
      'P',
      'W',
      'D',
      'L',
      'GW-GL',
      '+/-',
      'Pts',
      'Head-to-head',
    ]);
    expect(DEFAULT_STANDINGS_COLUMNS).toHaveLength(10);
  });

  it('hides D unless the season is Bo2', () => {
    render(
      <StandingsTable
        rows={rows}
        season={seasonDetail({ match_best_of: 3 })}
      />,
    );
    expect(headers()).not.toContain('D');
  });

  it('honours a custom column list', () => {
    render(
      <StandingsTable
        rows={rows}
        season={seasonDetail()}
        columns={['rank', 'team', 'points']}
      />,
    );
    expect(headers()).toEqual(['#', 'Team', 'Pts']);
  });

  it('lists the tiebreaker order in the footer, Buchholz for Swiss', () => {
    render(<StandingsTable rows={rows} season={seasonDetail()} />);
    expect(
      screen.getByTestId('season-standings-tiebreakers'),
    ).toHaveTextContent(
      'Head-to-head › Game difference › Buchholz › Coin flip',
    );
  });

  it('reads Sonneborn-Berger for round robin', () => {
    render(
      <StandingsTable
        rows={rows}
        season={seasonDetail({ format: 'single_round_robin' })}
      />,
    );
    expect(
      screen.getByTestId('season-standings-tiebreakers'),
    ).toHaveTextContent('Sonneborn-Berger');
  });

  it('uses the test-id prefix and stacks the record on phones', () => {
    render(
      <StandingsTable rows={rows} season={seasonDetail()} testIdPrefix="div" />,
    );
    expect(screen.getByTestId('div-table')).toBeInTheDocument();
    expect(screen.getByTestId('div-row-1')).toBeInTheDocument();
    expect(screen.getByTestId('div-mobile-1')).toHaveTextContent('1W 1D 0L');
    expect(screen.getByTestId('div-row-2')).toHaveTextContent('Withdrawn');
  });

  it('renders the withdrawn pill in the muted tone', () => {
    render(<StandingsTable rows={rows} season={seasonDetail()} />);
    expect(screen.getByText('Withdrawn')).toHaveClass('text-muted-foreground');
  });

  it('shows the empty message', () => {
    render(<StandingsTable rows={[]} season={seasonDetail()} />);
    expect(screen.getByText('No teams in this division.')).toBeInTheDocument();
  });
});
