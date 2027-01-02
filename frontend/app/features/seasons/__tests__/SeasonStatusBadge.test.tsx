// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { SeasonStatusBadge } from '../components/SeasonStatusBadge';
import {
  MATCH_STATUS_LABELS,
  SEASON_STATUS_LABELS,
  TEAM_STATUS_LABELS,
} from '../format';
import {
  MATCH_STATUS_TONE,
  RESPONSE_LABELS,
  RESPONSE_TONE,
  ROLE_LABELS,
  ROLE_TONE,
  SEASON_STATUS_TONE,
  TEAM_STATUS_TONE,
  TONE_CLASS,
  type SeasonPill,
} from '../statusTone';

afterEach(cleanup);

const cases: [SeasonPill['kind'], string, string, string][] = [
  ['season', 'draft', 'Draft', 'text-muted-foreground'],
  ['season', 'registration_open', 'Registration open', 'text-success'],
  ['season', 'registration_closed', 'Registration closed', 'text-info'],
  ['season', 'regular_season', 'Regular season', 'text-primary'],
  ['season', 'playoffs', 'Playoffs', 'text-primary'],
  ['season', 'completed', 'Completed', 'text-muted-foreground'],
  ['season', 'cancelled', 'Cancelled', 'text-error'],
  ['team', 'pending', 'Pending', 'text-warning'],
  ['team', 'approved', 'Approved', 'text-success'],
  ['team', 'rejected', 'Rejected', 'text-error'],
  ['team', 'withdrawn', 'Withdrawn', 'text-muted-foreground'],
  ['match', 'scheduled', 'Scheduled', 'text-info'],
  ['match', 'reported', 'Reported', 'text-warning'],
  ['match', 'completed', 'Completed', 'text-success'],
  ['match', 'forfeit', 'Forfeit', 'text-error'],
  ['match', 'cancelled', 'Cancelled', 'text-muted-foreground'],
  ['match', 'bye', 'Bye', 'text-muted-foreground'],
  ['response', 'acknowledged', 'Acknowledged', 'text-success'],
  ['response', 'disputed', 'Disputed', 'text-error'],
  ['response', 'none', 'Not answered', 'text-warning'],
  ['role', 'viewer_captain', 'You are captain', 'text-primary'],
  ['role', 'substitute', 'Substitute', 'text-info'],
  ['role', 'roster_locked', 'Roster locked', 'text-muted-foreground'],
  ['role', 'default_division', 'Default', 'text-muted-foreground'],
  ['role', 'default_template', 'Default', 'text-primary'],
  ['role', 'withdrawn', 'Withdrawn', 'text-muted-foreground'],
];

function pill(kind: SeasonPill['kind'], status: string): SeasonPill {
  return { kind, status } as SeasonPill;
}

describe('SeasonStatusBadge', () => {
  it.each(cases)('%s %s renders %s with %s', (kind, status, label, cls) => {
    render(<SeasonStatusBadge {...pill(kind, status)} data-testid="pill" />);
    const el = screen.getByTestId('pill');
    expect(el).toHaveTextContent(label);
    expect(el).toHaveClass(cls);
  });

  it('covers every status of every map', () => {
    const counts = {
      season: Object.keys(SEASON_STATUS_TONE).length,
      team: Object.keys(TEAM_STATUS_TONE).length,
      match: Object.keys(MATCH_STATUS_TONE).length,
      response: Object.keys(RESPONSE_TONE).length,
      role: Object.keys(ROLE_TONE).length,
    };
    for (const [kind, n] of Object.entries(counts)) {
      expect(cases.filter(([k]) => k === kind)).toHaveLength(n);
    }
  });

  it('passes data-testid through', () => {
    render(<SeasonStatusBadge kind="season" status="draft" data-testid="x" />);
    expect(screen.getByTestId('x')).toBeInTheDocument();
  });

  it('merges a caller className', () => {
    render(
      <SeasonStatusBadge
        kind="match"
        status="scheduled"
        className="ml-auto"
        data-testid="x"
      />,
    );
    expect(screen.getByTestId('x')).toHaveClass('ml-auto', 'text-info');
  });

  it('renders children before the label', () => {
    render(
      <SeasonStatusBadge kind="role" status="roster_locked" data-testid="x">
        <span data-testid="icon" />
      </SeasonStatusBadge>,
    );
    const el = screen.getByTestId('x');
    expect(el.firstChild).toBe(screen.getByTestId('icon'));
    expect(el).toHaveTextContent('Roster locked');
  });

  it('uses the roster badge size for substitutes', () => {
    render(
      <SeasonStatusBadge kind="role" status="substitute" data-testid="x" />,
    );
    expect(screen.getByTestId('x')).toHaveClass('text-[10px]');
  });

  it('renders an unknown status as raw muted text', () => {
    render(
      <SeasonStatusBadge
        kind="match"
        status={'paused' as never}
        data-testid="x"
      />,
    );
    const el = screen.getByTestId('x');
    expect(el).toHaveTextContent('paused');
    expect(el).toHaveClass('text-muted-foreground');
  });

  it('keys every tone map by its label map', () => {
    expect(Object.keys(SEASON_STATUS_TONE).sort()).toEqual(
      Object.keys(SEASON_STATUS_LABELS).sort(),
    );
    expect(Object.keys(TEAM_STATUS_TONE).sort()).toEqual(
      Object.keys(TEAM_STATUS_LABELS).sort(),
    );
    expect(Object.keys(MATCH_STATUS_TONE).sort()).toEqual(
      [...Object.keys(MATCH_STATUS_LABELS), 'bye'].sort(),
    );
    expect(Object.keys(RESPONSE_TONE).sort()).toEqual(
      Object.keys(RESPONSE_LABELS).sort(),
    );
    expect(Object.keys(ROLE_TONE).sort()).toEqual(
      Object.keys(ROLE_LABELS).sort(),
    );
  });

  it('never uses the live token', () => {
    for (const cls of Object.values(TONE_CLASS)) {
      expect(cls).not.toContain('live');
    }
  });
});
