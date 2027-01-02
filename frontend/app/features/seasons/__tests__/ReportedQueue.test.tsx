// @vitest-environment jsdom
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setViewportWidth } from '~/components/ui/data-table/__tests__/viewport';
import { useUserStore } from '~/store/userStore';
import { ReportedQueue } from '../components/ReportedQueue';
import { DEFAULT_REPORTED_MATCH_COLUMNS } from '../components/reportedMatchColumns';
import type { SeasonDetail } from '../schemas';
import { seasonDetail, seasonMatch } from './fixtures';
import { renderWithClient } from './renderWithClient';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({}));

const viewer = (over: Partial<SeasonDetail['viewer']>) => ({
  ...seasonDetail().viewer,
  ...over,
});
const staffOnly = seasonDetail({ viewer: viewer({ can_staff: true }) });

const reportedMatch = (pk: number, over = {}) =>
  seasonMatch(pk, {
    status: 'reported',
    reported_games: [
      { winner_team_id: 1, steam_match_id: null },
      { winner_team_id: 2, steam_match_id: null },
    ],
    reported_by_team_id: 1,
    viewer: { ...seasonMatch(1).viewer, can_staff: true },
    ...over,
  });

const matches = [
  reportedMatch(40),
  reportedMatch(41, {
    report_response: 'disputed',
    report_dispute_reason: 'Wrong winner',
  }),
  seasonMatch(42),
];

function headers(): string[] {
  return screen
    .getAllByRole('columnheader')
    .map((h) => h.textContent?.trim() ?? '');
}

beforeEach(() => {
  useUserStore.setState({ currentUser: { pk: 5 } as never });
});
afterEach(cleanup);

describe('ReportedQueue', () => {
  it('is shown to staff who are not admins and lists only reported matches', () => {
    renderWithClient(<ReportedQueue season={staffOnly} matches={matches} />);
    expect(screen.getByTestId('season-reported-row-40')).toBeInTheDocument();
    expect(screen.getByTestId('season-reported-row-41')).toBeInTheDocument();
    expect(screen.queryByTestId('season-reported-row-42')).toBeNull();
    expect(screen.getByTestId('season-reported-response-40')).toHaveTextContent(
      'Not answered',
    );
    expect(screen.getByTestId('season-reported-response-41')).toHaveTextContent(
      'DisputedWrong winner',
    );
  });

  it('is hidden for anonymous viewers and captains', () => {
    for (const v of [viewer({}), viewer({ is_captain: true, team_id: 1 })]) {
      renderWithClient(
        <ReportedQueue
          season={seasonDetail({ viewer: v })}
          matches={matches}
        />,
      );
      expect(screen.queryByTestId('season-reported-queue')).toBeNull();
      cleanup();
    }
  });

  it('uses the default column order with an actions column', () => {
    renderWithClient(<ReportedQueue season={staffOnly} matches={matches} />);
    expect(DEFAULT_REPORTED_MATCH_COLUMNS).toEqual([
      'match',
      'round',
      'score',
      'reported_by',
      'response',
      'scheduled',
    ]);
    expect(headers()).toEqual([
      'Match',
      'Round',
      'Reported',
      'Reported by',
      'Opponent',
      'Played',
      'Actions',
    ]);
  });

  it('renders opponent responses with brand tones', () => {
    renderWithClient(
      <ReportedQueue
        season={staffOnly}
        matches={[
          ...matches,
          reportedMatch(43, { report_response: 'acknowledged' }),
        ]}
      />,
    );
    const pill = (pk: number, label: string) =>
      within(screen.getByTestId(`season-reported-response-${pk}`)).getByText(
        label,
      );
    expect(pill(43, 'Acknowledged')).toHaveClass('text-success');
    expect(pill(41, 'Disputed')).toHaveClass('text-error');
    expect(pill(40, 'Not answered')).toHaveClass('text-warning');
  });

  it('right-aligns the reported score column', () => {
    renderWithClient(<ReportedQueue season={staffOnly} matches={matches} />);
    expect(screen.getByRole('columnheader', { name: 'Reported' })).toHaveClass(
      'text-right',
    );
    const cell = within(screen.getByTestId('season-reported-row-40')).getByText(
      '1–1',
    );
    expect(cell.closest('td')).toHaveClass('text-right', 'tabular-nums');
  });

  it('shows an empty message', () => {
    renderWithClient(<ReportedQueue season={staffOnly} matches={[]} />);
    expect(screen.getByTestId('season-reported-table')).toHaveTextContent(
      'No reports waiting for confirmation.',
    );
  });

  it('tones Confirm green and Reject red in the inline row actions', () => {
    const restore = setViewportWidth(1024);
    try {
      renderWithClient(<ReportedQueue season={staffOnly} matches={matches} />);
      expect(screen.getByTestId('season-reported-confirm-40')).toHaveClass(
        'bg-success-fill/45',
      );
      expect(screen.getByTestId('season-reported-reject-40')).toHaveClass(
        'bg-destructive-fill/60',
      );
    } finally {
      restore();
    }
  });

  it('opens the confirm dialog from a row action', () => {
    const restore = setViewportWidth(1024);
    try {
      renderWithClient(<ReportedQueue season={staffOnly} matches={matches} />);
      fireEvent.click(screen.getByTestId('season-reported-confirm-40'));
      expect(
        screen.getByTestId('season-confirm-report-dialog'),
      ).toBeInTheDocument();
    } finally {
      restore();
    }
  });
});
