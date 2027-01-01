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
import { removeTeamMember } from '../api';
import { LeaveTeamButton } from '../components/LeaveTeamButton';
import type { SeasonDetail } from '../schemas';
import { seasonDetail, seasonTeam, userSlim } from './fixtures';

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../api', () => ({ removeTeamMember: vi.fn() }));

const team = seasonTeam(2, { status: 'approved', captain: userSlim(20) });

function renderButton(status: SeasonDetail['status'], viewerPk: number) {
  useUserStore.setState({ currentUser: { pk: viewerPk } as never });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LeaveTeamButton season={seasonDetail({ status })} team={team} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(removeTeamMember).mockResolvedValue();
});
afterEach(cleanup);

describe('LeaveTeamButton', () => {
  it.each(['registration_open', 'registration_closed'] as const)(
    'is shown to a member during %s',
    (status) => {
      renderButton(status, 21);
      expect(screen.getByTestId('season-team-leave')).toBeInTheDocument();
    },
  );

  it.each(['regular_season', 'playoffs', 'completed'] as const)(
    'is hidden once the season is in %s',
    (status) => {
      renderButton(status, 21);
      expect(screen.queryByTestId('season-team-leave')).toBeNull();
    },
  );

  it('is hidden for the captain', () => {
    renderButton('registration_open', 20);
    expect(screen.queryByTestId('season-team-leave')).toBeNull();
  });

  it('removes the viewer after confirming', async () => {
    renderButton('registration_open', 21);
    fireEvent.click(screen.getByTestId('season-team-leave'));
    expect(
      await screen.findByTestId('season-team-leave-dialog'),
    ).toHaveTextContent('back to a league admin');
    fireEvent.click(screen.getByTestId('season-team-leave-confirm'));
    await waitFor(() =>
      expect(removeTeamMember).toHaveBeenCalledWith(7, 2, 21),
    );
  });
});
