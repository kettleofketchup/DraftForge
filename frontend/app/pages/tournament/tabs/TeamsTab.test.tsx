// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  getTournamentViewer: vi.fn(),
  panel: vi.fn(),
}));

vi.mock('~/features/tournament-viewer/api', () => ({
  getTournamentViewer: mocks.getTournamentViewer,
}));
vi.mock(
  '~/features/discord-server-management/DiscordTeamChannelsPanel',
  () => ({
    DiscordTeamChannelsPanel: (props: unknown) => {
      mocks.panel(props);
      return <div data-testid="discord-team-channels" />;
    },
  }),
);
vi.mock('~/features/discord-server-management/queries', () => ({
  useServerManagement: () => ({ data: { viewer: { can_manage: true } } }),
}));
vi.mock('~/components/team/manage/TeamLeadershipAlert', () => ({
  TeamLeadershipAlert: () => null,
}));
vi.mock('~/components/team/manage/useTeamManagement', () => ({
  useCanEditCurrentTournament: () => true,
}));
vi.mock('~/components/team/searchTeams', () => ({
  SearchTeamsDropdown: () => null,
}));
vi.mock('~/components/teamdraft/CompletedTeamDraftView', () => ({
  TeamCard: () => null,
}));
vi.mock('~/components/teamdraft/draftModal', () => ({
  DraftModal: () => null,
}));
vi.mock('~/components/tournament/captains/captainSelectionModal', () => ({
  CaptainSelectionModal: () => null,
}));
vi.mock('~/components/ui/shared-popover-context', () => ({
  useSharedPopoverActions: () => ({ openTeamModal: vi.fn() }),
}));
vi.mock('~/pages/tournament/hasErrors', () => ({ hasErrors: () => null }));
vi.mock('./teams/randomTeamsModal', () => ({
  RandomizeTeamsModal: () => null,
}));

import { useUserStore } from '~/store/userStore';
import { TeamsTab } from './TeamsTab';

const viewer = (can: boolean) => ({
  can_edit_tournament: true,
  discord_management_enabled: true,
  can_manage_discord_channels: can,
});

function mount() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <TeamsTab />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useUserStore.setState({
    currentUser: { pk: 42, username: 'staff', is_staff: false },
    tournament: {
      pk: 11,
      organization_pk: 4,
      league_pk: 2,
      teams: [],
      users: [],
    },
  } as never);
});
afterEach(cleanup);

describe('TeamsTab Discord team channels', () => {
  it('mounts the panel for the tournament when the viewer can manage channels', async () => {
    mocks.getTournamentViewer.mockResolvedValue(viewer(true));
    mount();
    expect(
      await screen.findByTestId('discord-team-channels'),
    ).toBeInTheDocument();
    expect(mocks.getTournamentViewer).toHaveBeenCalledWith(11);
    expect(mocks.panel).toHaveBeenCalledWith({
      scope: { kind: 'tournament', id: 11 },
      orgId: 4,
      viewerIsOrgAdmin: true,
    });
  });

  it('omits the panel when the viewer cannot manage channels', async () => {
    mocks.getTournamentViewer.mockResolvedValue(viewer(false));
    mount();
    await waitFor(() => expect(mocks.getTournamentViewer).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 0));
    expect(
      screen.queryByTestId('discord-team-channels'),
    ).not.toBeInTheDocument();
  });

  it('omits the panel while the viewer query is loading', () => {
    mocks.getTournamentViewer.mockReturnValue(new Promise(() => {}));
    mount();
    expect(
      screen.queryByTestId('discord-team-channels'),
    ).not.toBeInTheDocument();
  });
});
