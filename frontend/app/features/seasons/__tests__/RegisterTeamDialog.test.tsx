// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { USER_SEARCH_DEBOUNCE_MS } from '~/lib/userSearch';
import { useUserStore } from '~/store/userStore';
import { getEligibleUsers, getSeason, registerTeam } from '../api';
import { RegisterTeamDialog } from '../components/RegisterTeamDialog';
import { eligibleUser, seasonDetail, seasonTeam, userSlim } from './fixtures';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({
  getSeason: vi.fn(),
  getEligibleUsers: vi.fn(),
  registerTeam: vi.fn(),
}));

const ME = userSlim(5, { username: 'captainme', nickname: 'Cap Me' });
const ALICE = eligibleUser(30, { username: 'alice', nickname: 'Alice' });

function renderDialog() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <RegisterTeamDialog seasonId={7} leagueId={3} onOpenChange={vi.fn()} />
    </QueryClientProvider>,
  );
}

async function typeIntoPicker(text: string) {
  fireEvent.change(await screen.findByTestId('season-register-picker-input'), {
    target: { value: text },
  });
  await act(async () => {
    vi.advanceTimersByTime(USER_SEARCH_DEBOUNCE_MS + 10);
  });
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  vi.clearAllMocks();
  useUserStore.setState({ currentUser: ME as never });
  vi.mocked(getSeason).mockResolvedValue(
    seasonDetail({
      status: 'registration_open',
      roster_min: 2,
      roster_max: 3,
      viewer: {
        ...seasonDetail().viewer,
        pk: 5,
        can_register: true,
        roster_locked: false,
      },
    }),
  );
  vi.mocked(registerTeam).mockResolvedValue(seasonTeam(9));
});
afterEach(() => {
  vi.useRealTimers();
  cleanup();
});

describe('RegisterTeamDialog', () => {
  it('lists the current user as captain, not removable, with a live count', async () => {
    renderDialog();
    const captain = screen.getByTestId('season-register-captain');
    expect(captain).toHaveTextContent('Cap Me');
    expect(captain).toHaveTextContent('Captain');
    expect(
      within(captain).getByTestId('roster-status-captain'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('season-register-remove-5')).toBeNull();
    expect(
      await screen.findByText('1 of 2-3', { exact: false }),
    ).toBeInTheDocument();
  });

  it('shows MMR for a result that has it, in the option and the picked row', async () => {
    const BIRCH = eligibleUser(31, { nickname: 'Birch', league_mmr: 4500 });
    vi.mocked(getEligibleUsers).mockResolvedValue({
      mode: 'search',
      results: [BIRCH, ALICE],
    });
    renderDialog();
    await typeIntoPicker('bir');
    expect(
      await screen.findByTestId('season-register-picker-option-31'),
    ).toHaveTextContent('4500 MMR');
    expect(
      screen.getByTestId('season-register-picker-option-30'),
    ).not.toHaveTextContent(/mmr/i);
    fireEvent.click(screen.getByTestId('season-register-picker-option-31'));
    expect(screen.getByTestId('season-register-member-31')).toHaveTextContent(
      '4500 MMR',
    );
    expect(screen.getByTestId('season-register-captain')).not.toHaveTextContent(
      /mmr/i,
    );
    expect(screen.getByTestId('season-register-roster')).not.toHaveTextContent(
      /total/i,
    );
  });

  it('search mode sends user_id references and shows no MMR when it is null', async () => {
    vi.mocked(getEligibleUsers).mockResolvedValue({
      mode: 'search',
      results: [ALICE],
    });
    renderDialog();
    await typeIntoPicker('ali');
    fireEvent.click(
      await screen.findByTestId('season-register-picker-option-30'),
    );
    expect(screen.getByTestId('season-register-count')).toHaveTextContent(
      '2 of 2-3',
    );
    expect(screen.getByTestId('season-register-dialog')).not.toHaveTextContent(
      /mmr/i,
    );
    fireEvent.change(screen.getByTestId('season-register-name'), {
      target: { value: 'Ancient Apparitions' },
    });
    fireEvent.click(screen.getByTestId('season-register-submit'));
    await waitFor(() =>
      expect(registerTeam).toHaveBeenCalledWith(7, {
        name: 'Ancient Apparitions',
        members: [{ user_id: 30, discord_username: null, role: 'player' }],
      }),
    );
  });

  it('exact mode asks for the exact Discord username and sends it', async () => {
    vi.mocked(getEligibleUsers).mockResolvedValue({
      mode: 'exact',
      results: [],
    });
    renderDialog();
    await typeIntoPicker('al');
    expect(
      await screen.findByTestId('season-register-picker-exact-hint'),
    ).toHaveTextContent('Enter the exact Discord username');
    expect(getEligibleUsers).toHaveBeenCalledTimes(1);

    vi.mocked(getEligibleUsers).mockResolvedValue({
      mode: 'exact',
      results: [ALICE],
    });
    await typeIntoPicker('ali');
    await typeIntoPicker('alice');
    expect(getEligibleUsers).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId('season-register-picker-option-30')).toBeNull();
    fireEvent.keyDown(screen.getByTestId('season-register-picker-input'), {
      key: 'Enter',
    });

    fireEvent.click(
      await screen.findByTestId('season-register-picker-option-30'),
    );
    expect(getEligibleUsers).toHaveBeenCalledTimes(2);
    expect(vi.mocked(getEligibleUsers).mock.calls[1][1]).toBe('alice');
    fireEvent.change(screen.getByTestId('season-register-name'), {
      target: { value: 'Team X' },
    });
    fireEvent.click(screen.getByTestId('season-register-submit'));
    await waitFor(() =>
      expect(registerTeam).toHaveBeenCalledWith(7, {
        name: 'Team X',
        members: [{ user_id: null, discord_username: 'alice', role: 'player' }],
      }),
    );
  });

  it('requires a team name', async () => {
    renderDialog();
    fireEvent.click(screen.getByTestId('season-register-submit'));
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Team name is required',
    );
    expect(registerTeam).not.toHaveBeenCalled();
  });
});
