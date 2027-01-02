// @vitest-environment jsdom
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useUserStore } from '~/store/userStore';
import { MatchActions } from '../components/MatchActions';
import { hasMatchActions, staffActions } from '../components/matchActionRules';
import type { MatchViewerOut, SeasonMatchOut } from '../schemas';
import { seasonDetail, seasonMatch, teamSlim } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({}));

const NONE: MatchViewerOut = {
  can_staff: false,
  can_report: false,
  can_respond: false,
  can_propose_reschedule: false,
  can_respond_reschedule: false,
  can_withdraw_reschedule: false,
};

const staffSeason = seasonDetail({
  viewer: { ...seasonDetail().viewer, can_staff: true },
});
const adminSeason = seasonDetail({
  viewer: { ...seasonDetail().viewer, can_staff: true, can_manage: true },
});

function match(
  viewer: Partial<MatchViewerOut>,
  over: Partial<SeasonMatchOut> = {},
): SeasonMatchOut {
  return seasonMatch(40, { viewer: { ...NONE, ...viewer }, ...over });
}

function renderActions(m: SeasonMatchOut, season = staffSeason) {
  return renderWithClient(<MatchActions season={season} match={m} />);
}

const reported = {
  status: 'reported' as const,
  reported_games: [
    { winner_team_id: 1, steam_match_id: null },
    { winner_team_id: 1, steam_match_id: null },
  ],
  reported_by_team_id: 1,
};

function ids(): string[] {
  return Array.from(
    screen.getByTestId('season-match-actions-40').querySelectorAll('button'),
    (b) => b.getAttribute('data-testid') ?? '',
  );
}

beforeEach(() => {
  useUserStore.setState({ currentUser: { pk: 5 } as never });
});
afterEach(cleanup);

describe('MatchActions', () => {
  it('shows Report result only when can_report', () => {
    renderActions(match({ can_report: true }));
    expect(ids()).toEqual(['season-match-report-40']);
    cleanup();
    renderActions(match({}));
    expect(ids()).toEqual([]);
  });

  it('opens the report dialog', () => {
    renderActions(match({ can_report: true }));
    fireEvent.click(screen.getByTestId('season-match-report-40'));
    expect(screen.getByTestId('season-report-dialog')).toBeInTheDocument();
  });

  it('offers Acknowledge and Dispute when can_respond', () => {
    renderActions(match({ can_respond: true }, reported));
    expect(ids()).toEqual([
      'season-match-acknowledge-40',
      'season-match-dispute-40',
    ]);
    expect(screen.getByTestId('season-match-response-40')).toHaveTextContent(
      'Team 1 2–0 Team 2',
    );
  });

  it('gives staff Confirm, Reject and Set result on a reported match', () => {
    renderActions(match({ can_staff: true }, reported));
    expect(ids()).toEqual([
      'season-match-confirm-40',
      'season-match-reject-40',
      'season-match-result-40',
    ]);
  });

  it('renders Confirm as the confirm button and Reject as destructive', () => {
    renderActions(match({ can_staff: true }, reported));
    const confirm = screen.getByTestId('season-match-confirm-40').className;
    expect(confirm).toContain('--brand-gradient');
    expect(confirm).not.toContain('bg-brand-secondary');
    expect(screen.getByTestId('season-match-reject-40').className).toContain(
      'bg-brand-error-action',
    );
    expect(screen.getByTestId('season-match-result-40').className).toContain(
      'bg-brand-secondary',
    );
  });

  it('flags only the reported Confirm action as a confirmation', () => {
    const flagged = (m: SeasonMatchOut) =>
      staffActions(m, adminSeason)
        .filter((a) => a.confirm)
        .map((a) => a.testId);
    expect(flagged(match({ can_staff: true }, reported))).toEqual([
      'season-match-confirm-40',
    ]);
    expect(flagged(match({ can_staff: true }))).toEqual([]);
    expect(
      flagged(
        match(
          { can_staff: true },
          { status: 'completed', team_a_wins: 2, winner_id: 1 },
        ),
      ),
    ).toEqual([]);
  });

  it('gives staff Set result and Set time on a scheduled match, Cancel to admins only', () => {
    renderActions(match({ can_staff: true }));
    expect(ids()).toEqual([
      'season-match-result-40',
      'season-match-set-time-40',
    ]);
    cleanup();
    renderActions(match({ can_staff: true }), adminSeason);
    expect(ids()).toContain('season-match-cancel-40');
  });

  it('never offers Cancel on a playoff match', () => {
    renderActions(
      match({ can_staff: true }, { stage: 'playoff' }),
      adminSeason,
    );
    expect(ids()).not.toContain('season-match-cancel-40');
  });

  it('shows nothing for conflict-of-interest staff or a half-filled playoff match', () => {
    const conflicted = match({ can_staff: false }, reported);
    expect(hasMatchActions(conflicted, staffSeason)).toBe(false);
    const halfFilled = match(
      {},
      { stage: 'playoff', round: 2, team_a: teamSlim(1), team_b: null },
    );
    expect(hasMatchActions(halfFilled, adminSeason)).toBe(false);
    renderActions(conflicted);
    expect(ids()).toEqual([]);
  });

  it('asks staff to check an unacknowledged report before confirming', () => {
    renderActions(match({ can_staff: true }, reported));
    fireEvent.click(screen.getByTestId('season-match-confirm-40'));
    expect(
      screen.getByTestId('season-confirm-report-description'),
    ).toHaveTextContent('has not acknowledged');
  });

  it('shows the dispute reason in the confirm dialog', () => {
    renderActions(
      match(
        { can_staff: true },
        {
          ...reported,
          report_response: 'disputed',
          report_dispute_reason: 'Game 2 went to us',
        },
      ),
    );
    fireEvent.click(screen.getByTestId('season-match-confirm-40'));
    expect(
      screen.getByTestId('season-confirm-report-description'),
    ).toHaveTextContent('Game 2 went to us');
  });

  it('offers a correction on a decided match to admins only', () => {
    const done = match(
      { can_staff: true },
      { status: 'completed', team_a_wins: 2, winner_id: 1 },
    );
    renderActions(done, adminSeason);
    expect(ids()).toEqual(['season-match-correct-40']);
    fireEvent.click(screen.getByTestId('season-match-correct-40'));
    expect(screen.getByTestId('season-staff-result-submit')).toHaveTextContent(
      'Save correction',
    );
    cleanup();
    renderActions(done, staffSeason);
    expect(ids()).toEqual([]);
  });

  it('shows Propose new time only when can_propose_reschedule', () => {
    renderActions(match({ can_propose_reschedule: true }));
    expect(ids()).toEqual(['season-match-propose-40']);
    fireEvent.click(screen.getByTestId('season-match-propose-40'));
    expect(screen.getByTestId('season-reschedule-dialog')).toBeInTheDocument();
    cleanup();
    renderActions(match({ can_propose_reschedule: false }));
    expect(screen.queryByTestId('season-match-propose-40')).toBeNull();
  });

  it('offers no staff actions outside a live season', () => {
    renderActions(
      match({ can_staff: true }, reported),
      seasonDetail({ ...staffSeason, status: 'completed' }),
    );
    expect(ids()).toEqual([]);
  });
});
