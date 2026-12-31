// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';
import { toast } from 'sonner';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { USER_SEARCH_DEBOUNCE_MS } from '~/lib/userSearch';
import { useUserStore } from '~/store/userStore';
import { addTeamMember, getEligibleUsers, removeTeamMember } from '../api';
import { REAPPROVAL_WARNING, RosterEditor } from '../components/RosterEditor';
import type { MmrCapViolationOut, SeasonTeamOut } from '../schemas';
import { eligibleUser, member, seasonDetail, seasonTeam } from './fixtures';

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
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: { pk: 20 } as never });
  vi.mocked(removeTeamMember).mockResolvedValue();
  vi.mocked(getEligibleUsers).mockResolvedValue({
    mode: 'search',
    results: [],
  });
});
afterEach(() => {
  vi.useRealTimers();
  cleanup();
});

const PIKE = eligibleUser(41, { nickname: 'Pike', league_mmr: 6900 });

function capError(over: Partial<MmrCapViolationOut>) {
  return {
    response: {
      data: {
        detail: 'This change would put a member above the maximum player MMR.',
        code: 'mmr_cap_exceeded',
        mmr_cap: {
          cap_kind: 'player_max',
          limit: 6500,
          actual: null,
          member_user_id: 41,
          ...over,
        },
      },
    },
  };
}

async function addPike(error: unknown) {
  vi.mocked(getEligibleUsers).mockResolvedValue({
    mode: 'search',
    results: [PIKE],
  });
  vi.mocked(addTeamMember).mockRejectedValue(error);
  renderEditor(team('pending'));
  fireEvent.change(screen.getByTestId('season-roster-picker-input'), {
    target: { value: 'pik' },
  });
  await act(async () => {
    vi.advanceTimersByTime(USER_SEARCH_DEBOUNCE_MS + 10);
  });
  fireEvent.click(await screen.findByTestId('season-roster-picker-option-41'));
  await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
  return vi.mocked(toast.error).mock.calls[0][0];
}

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

  it('shows each member MMR, the over-cap marker and the summary', () => {
    renderEditor(
      seasonTeam(2, {
        status: 'pending',
        members: [
          member(20, { league_mmr: 5900 }),
          member(21, { league_mmr: 6900 }),
        ],
        team_mmr_total_cap: 25000,
        player_mmr_cap: 6500,
        total_mmr: 12800,
        average_mmr: 6400,
        max_member_mmr: 6900,
      }),
    );
    expect(screen.getByTestId('season-roster-edit-20')).toHaveTextContent(
      '5900 MMR',
    );
    expect(screen.getByTestId('roster-member-over-cap-21')).toBeInTheDocument();
    expect(
      screen.getByTestId('season-roster-editor-mmr-summary'),
    ).toHaveTextContent('Team MMR 12800 / 25000');
  });

  it('shows the picker MMR on each option', async () => {
    vi.mocked(getEligibleUsers).mockResolvedValue({
      mode: 'search',
      results: [PIKE],
    });
    renderEditor(team('pending'));
    fireEvent.change(screen.getByTestId('season-roster-picker-input'), {
      target: { value: 'pik' },
    });
    await act(async () => {
      vi.advanceTimersByTime(USER_SEARCH_DEBOUNCE_MS + 10);
    });
    expect(
      await screen.findByTestId('season-roster-picker-option-41'),
    ).toHaveTextContent('6900 MMR');
  });

  it('player cap refusal with actual names the picked player', async () => {
    expect(await addPike(capError({ actual: 6900 }))).toBe(
      'Pike has 6900 MMR; the maximum player MMR is 6500.',
    );
  });

  it('player cap refusal without actual', async () => {
    expect(await addPike(capError({}))).toBe(
      'Pike is above the maximum player MMR of 6500.',
    );
  });

  it('team total refusal with actual', async () => {
    expect(
      await addPike(
        capError({
          cap_kind: 'team_total',
          limit: 25000,
          actual: 25400,
          member_user_id: null,
        }),
      ),
    ).toBe('Team MMR would be 25400, over the cap of 25000 by 400.');
  });

  it('team total refusal without actual', async () => {
    expect(
      await addPike(
        capError({
          cap_kind: 'team_total',
          limit: 25000,
          member_user_id: null,
        }),
      ),
    ).toBe('This would put the team over its MMR total cap of 25000.');
  });
});
