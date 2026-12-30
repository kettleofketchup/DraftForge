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
import { useUserStore } from '~/store/userStore';
import { getEligibleUsers, removeTeamMember } from '../api';
import { REAPPROVAL_WARNING, RosterEditor } from '../components/RosterEditor';
import type { SeasonTeamOut } from '../schemas';
import { member, seasonDetail, seasonTeam } from './fixtures';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  getEligibleUsers: vi.fn(),
  addTeamMember: vi.fn(),
  removeTeamMember: vi.fn(),
  changeMemberRole: vi.fn(),
  renameTeam: vi.fn(),
}));

function season(rosterLocked: boolean) {
  return seasonDetail({
    status: 'registration_open',
    viewer: {
      ...seasonDetail().viewer,
      pk: 20,
      team_id: 2,
      is_captain: true,
      roster_locked: rosterLocked,
    },
  });
}

function renderEditor(team: SeasonTeamOut, rosterLocked = false) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <RosterEditor season={season(rosterLocked)} team={team} />
    </QueryClientProvider>,
  );
}

const team = (status: SeasonTeamOut['status']) =>
  seasonTeam(2, { status, members: [member(20), member(21)] });

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 20 } as never });
  vi.mocked(removeTeamMember).mockResolvedValue();
  vi.mocked(getEligibleUsers).mockResolvedValue({
    mode: 'search',
    results: [],
  });
});
afterEach(cleanup);

describe('RosterEditor', () => {
  it('shows a lock badge and no edit controls after roster lock', () => {
    renderEditor(team('approved'), true);
    expect(screen.getByTestId('season-roster-lock')).toHaveTextContent(
      'Roster locked',
    );
    expect(screen.queryByTestId('season-roster-remove-21')).toBeNull();
    expect(screen.queryByTestId('season-roster-picker')).toBeNull();
    expect(screen.queryByTestId('season-team-rename')).toBeNull();
  });

  it('renders the lock pill in the muted tone', () => {
    renderEditor(team('approved'), true);
    expect(screen.getByTestId('season-roster-lock')).toHaveClass(
      'text-muted-foreground',
    );
  });

  it('marks the captain with the shared roster badge', () => {
    renderEditor(team('pending'));
    expect(screen.getByTestId('roster-status-captain')).toHaveTextContent(
      'Captain',
    );
  });

  it('never offers removing the captain', () => {
    renderEditor(team('pending'));
    expect(screen.queryByTestId('season-roster-remove-20')).toBeNull();
    expect(screen.queryByTestId('season-roster-role-20')).toBeNull();
    expect(screen.getByTestId('season-roster-remove-21')).toBeInTheDocument();
  });

  it('renders the role picker with the brand select trigger', () => {
    renderEditor(team('pending'));
    expect(screen.getByTestId('season-roster-role-21')).toHaveClass(
      'from-selection/20',
      'w-full',
      'sm:w-36',
    );
  });

  it('changes a pending team without a confirm step', async () => {
    renderEditor(team('pending'));
    fireEvent.click(screen.getByTestId('season-roster-remove-21'));
    await waitFor(() =>
      expect(removeTeamMember).toHaveBeenCalledWith(7, 2, 21),
    );
    expect(screen.queryByTestId('season-roster-confirm-dialog')).toBeNull();
  });

  it('warns that changing an approved team sends it back for approval', async () => {
    renderEditor(team('approved'));
    fireEvent.click(screen.getByTestId('season-roster-remove-21'));
    expect(
      await screen.findByTestId('season-roster-confirm-dialog'),
    ).toHaveTextContent(REAPPROVAL_WARNING);
    expect(removeTeamMember).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('season-roster-confirm'));
    await waitFor(() =>
      expect(removeTeamMember).toHaveBeenCalledWith(7, 2, 21),
    );
  });
});
