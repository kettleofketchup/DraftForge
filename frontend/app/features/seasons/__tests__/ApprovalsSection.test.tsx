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
  name: 'Tusk Riders',
  status: 'pending',
  total_mmr: 27300,
  average_mmr: 5460,
  max_member_mmr: 6400,
  team_mmr_total_cap: 25000,
  player_mmr_cap: 6500,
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

  it('shows the total against the caps and who joins the league', () => {
    renderSection([seasonTeam(1), pendingOverCap]);
    expect(screen.queryByTestId('season-approval-row-1')).toBeNull();
    const mmr = screen.getByTestId('season-approval-mmr-2');
    expect(mmr).toHaveTextContent('Total 27300 / cap 25000');
    expect(mmr).toHaveTextContent('Over by 2300');
    expect(mmr).toHaveTextContent('Max 6400 / 6500');
    expect(screen.getByTestId('season-approval-joining-2')).toHaveTextContent(
      'Will become league members: Newcomer',
    );
  });

  it('tones Approve green', () => {
    renderSection([seasonTeam(3, { status: 'pending' })]);
    expect(screen.getByTestId('season-approval-approve-3')).toHaveClass(
      'bg-success-fill/45',
    );
  });

  it('shows no overage or player line when under the cap without a player cap', () => {
    renderSection([
      seasonTeam(4, {
        status: 'pending',
        total_mmr: 23400,
        max_member_mmr: 5900,
        team_mmr_total_cap: 25000,
      }),
    ]);
    const mmr = screen.getByTestId('season-approval-mmr-4');
    expect(mmr).toHaveTextContent('Total 23400 / cap 25000');
    expect(mmr).not.toHaveTextContent('Over by');
    expect(mmr).not.toHaveTextContent('Max');
  });

  it('says no cap when the team total is uncapped', () => {
    renderSection([seasonTeam(5, { status: 'pending', total_mmr: 9000 })]);
    expect(screen.getByTestId('season-approval-mmr-5')).toHaveTextContent(
      'Total 9000 / no cap',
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
    expect(
      screen.getByTestId('season-approve-anyway-dialog'),
    ).toHaveTextContent(
      'Tusk Riders total 27300 MMR, above the team cap of 25000.',
    );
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

  it('names the member above the player cap in the override dialog', async () => {
    renderSection([
      seasonTeam(6, {
        status: 'pending',
        total_mmr: 20000,
        max_member_mmr: 6900,
        team_mmr_total_cap: 25000,
        player_mmr_cap: 6500,
        members: [
          member(60, { league_mmr: 3000 }),
          member(61, {
            league_mmr: 6900,
            user: userSlim(61, { nickname: 'Pike' }),
          }),
        ],
      }),
    ]);
    fireEvent.click(screen.getByTestId('season-approval-approve-6'));
    const dialog = await screen.findByTestId('season-approve-anyway-dialog');
    expect(dialog).toHaveTextContent(
      'Pike has 6900 MMR, above the player cap of 6500.',
    );
    expect(dialog).not.toHaveTextContent('team cap');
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

  it('describes a server refusal from its mmr_cap payload', async () => {
    vi.mocked(decideTeam).mockRejectedValueOnce({
      response: {
        data: {
          detail: 'Over cap.',
          code: 'mmr_cap_exceeded',
          mmr_cap: {
            cap_kind: 'team_total',
            limit: 25000,
            actual: 25400,
            member_user_id: null,
          },
        },
      },
    });
    renderSection([seasonTeam(3, { status: 'pending' })]);
    fireEvent.click(screen.getByTestId('season-approval-approve-3'));
    expect(
      await screen.findByTestId('season-approve-anyway-dialog'),
    ).toHaveTextContent(
      'Team MMR would be 25400, over the cap of 25000 by 400.',
    );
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
