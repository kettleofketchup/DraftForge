// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setViewportWidth } from '~/components/ui/data-table/__tests__/viewport';
import { decideTeam } from '../api';
import { ApprovalsSection } from '../components/ApprovalsSection';
import type { SeasonTeamOut } from '../schemas';
import { member, seasonDetail, seasonTeam, userSlim } from './fixtures';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError, success: vi.fn() } }));
vi.mock('../api', () => ({ decideTeam: vi.fn() }));

const season = seasonDetail({ status: 'registration_open' });
let restore: () => void;

function renderSection(teams: SeasonTeamOut[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ApprovalsSection season={season} teams={teams} />
    </QueryClientProvider>,
  );
}

const pendingOverCap = seasonTeam(2, {
  status: 'pending',
  average_mmr: 4200,
  effective_mmr_cap: 4000,
  members: [
    member(20, { is_league_member: true }),
    member(21, {
      is_league_member: false,
      user: userSlim(21, { nickname: 'Newcomer' }),
    }),
  ],
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(decideTeam).mockResolvedValue(seasonTeam(2));
  restore = setViewportWidth(1024);
});
afterEach(() => {
  restore();
  cleanup();
});

describe('ApprovalsSection', () => {
  it('renders nothing without pending teams', () => {
    const { container } = renderSection([seasonTeam(1)]);
    expect(container).toBeEmptyDOMElement();
  });

  it('shows the average against the cap and who joins the league', () => {
    renderSection([seasonTeam(1), pendingOverCap]);
    expect(screen.queryByTestId('season-approval-row-1')).toBeNull();
    expect(screen.getByTestId('season-approval-mmr-2')).toHaveTextContent(
      'Avg MMR 4200 / cap 4000',
    );
    expect(screen.getByTestId('season-approval-joining-2')).toHaveTextContent(
      'Will become league members: Newcomer',
    );
  });

  it('tones Approve green', () => {
    renderSection([seasonTeam(3, { status: 'pending' })]);
    expect(screen.getByTestId('season-approval-approve-3')).toHaveClass(
      'bg-success/45',
    );
  });

  it('approves directly when under the cap', async () => {
    renderSection([seasonTeam(3, { status: 'pending' })]);
    fireEvent.click(screen.getByTestId('season-approval-approve-3'));
    await waitFor(() =>
      expect(decideTeam).toHaveBeenCalledWith(7, 3, {
        status: 'approved',
        reason: '',
        division_id: null,
        override_mmr_cap: false,
      }),
    );
  });

  it('asks to approve anyway when over the cap and sends the override', async () => {
    renderSection([pendingOverCap]);
    fireEvent.click(screen.getByTestId('season-approval-approve-2'));
    expect(await screen.findByText('Approve anyway?')).toBeInTheDocument();
    expect(decideTeam).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('season-approve-anyway'));
    await waitFor(() =>
      expect(decideTeam).toHaveBeenCalledWith(
        7,
        2,
        expect.objectContaining({ override_mmr_cap: true }),
      ),
    );
  });

  it('offers approve anyway after an mmr_cap_exceeded response', async () => {
    vi.mocked(decideTeam).mockRejectedValueOnce({
      response: { data: { detail: 'Over cap.', code: 'mmr_cap_exceeded' } },
    });
    renderSection([seasonTeam(3, { status: 'pending' })]);
    fireEvent.click(screen.getByTestId('season-approval-approve-3'));
    fireEvent.click(await screen.findByTestId('season-approve-anyway'));
    await waitFor(() => expect(decideTeam).toHaveBeenCalledTimes(2));
    expect(vi.mocked(decideTeam).mock.calls[1][2]).toMatchObject({
      override_mmr_cap: true,
    });
    expect(toastError).not.toHaveBeenCalled();
  });

  it('rejects with a reason', async () => {
    renderSection([seasonTeam(3, { status: 'pending' })]);
    fireEvent.click(screen.getByTestId('season-approval-reject-3'));
    fireEvent.change(await screen.findByTestId('season-reject-reason'), {
      target: { value: 'Roster too small' },
    });
    fireEvent.click(screen.getByTestId('season-reject-confirm'));
    await waitFor(() =>
      expect(decideTeam).toHaveBeenCalledWith(7, 3, {
        status: 'rejected',
        reason: 'Roster too small',
        division_id: null,
        override_mmr_cap: false,
      }),
    );
  });
});
