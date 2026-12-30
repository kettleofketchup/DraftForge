// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { MatchCard } from '../components/MatchCard';
import { seasonMatch } from './fixtures';

afterEach(cleanup);

const TZ = 'America/New_York';

describe('MatchCard', () => {
  it('renders a bye', () => {
    render(
      <MatchCard
        match={seasonMatch(1, { team_b: null, status: 'completed' })}
        timezone={TZ}
      />,
    );
    expect(screen.getByTestId('season-match-status-1')).toHaveTextContent(
      'Bye',
    );
    expect(screen.getByTestId('season-match-1')).toHaveTextContent('has a bye');
    expect(screen.queryByTestId('season-match-time-1')).toBeNull();
  });

  it.each([
    ['scheduled', 'text-info'],
    ['reported', 'text-warning'],
    ['completed', 'text-success'],
    ['forfeit', 'text-error'],
    ['cancelled', 'text-muted-foreground'],
  ] as const)(
    'renders the %s status pill with the brand tone',
    (status, tone) => {
      render(<MatchCard match={seasonMatch(7, { status })} timezone={TZ} />);
      expect(screen.getByTestId('season-match-status-7')).toHaveClass(tone);
    },
  );

  it('renders the bye pill muted', () => {
    render(
      <MatchCard
        match={seasonMatch(8, { team_b: null, status: 'completed' })}
        timezone={TZ}
      />,
    );
    const pill = screen.getByTestId('season-match-status-8');
    expect(pill).toHaveTextContent('Bye');
    expect(pill).toHaveClass('text-muted-foreground');
  });

  it('renders a completed score', () => {
    render(
      <MatchCard
        match={seasonMatch(2, {
          status: 'completed',
          team_a_wins: 1,
          team_b_wins: 1,
        })}
        timezone={TZ}
      />,
    );
    expect(screen.getByTestId('season-match-score-2')).toHaveTextContent('1–1');
    expect(screen.getByTestId('season-match-status-2')).toHaveTextContent(
      'Completed',
    );
    expect(screen.getByTestId('season-match-2')).toHaveTextContent('Week 1');
  });

  it('shows vs before a result and TBD for an unknown team', () => {
    render(
      <MatchCard
        match={seasonMatch(3, { stage: 'playoff', team_b: null })}
        timezone={TZ}
        roundLabel="Final"
      />,
    );
    expect(screen.getByTestId('season-match-score-3')).toHaveTextContent('vs');
    expect(screen.getByTestId('season-match-team-b-3')).toHaveTextContent(
      'TBD',
    );
    expect(screen.getByTestId('season-match-3')).toHaveTextContent('Final');
  });

  it('shows local time with the league timezone in a tooltip', async () => {
    render(<MatchCard match={seasonMatch(4)} timezone={TZ} />);
    const time = screen.getByTestId('season-match-time-4');
    expect(time).toHaveAttribute('datetime', '2026-12-07T00:00:00Z');
    fireEvent.focus(time);
    expect(await screen.findByRole('tooltip')).toHaveTextContent(`(${TZ})`);
  });

  it('renders no action buttons by default', () => {
    render(<MatchCard match={seasonMatch(5)} timezone={TZ} />);
    expect(screen.queryAllByRole('button')).toHaveLength(0);
  });

  it('renders the actions slot', () => {
    render(
      <MatchCard
        match={seasonMatch(6)}
        timezone={TZ}
        actions={<span data-testid="slot">x</span>}
      />,
    );
    expect(screen.getByTestId('slot')).toBeInTheDocument();
  });
});
