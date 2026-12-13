// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { TournamentType } from '~/components/tournament/types';
import { useUserStore } from '~/store/userStore';
import { TeamsTab } from './TeamsTab';

const panel = vi.hoisted(() => vi.fn());
vi.mock('~/features/discord-team-channels/DiscordTeamChannelsPanel', () => ({
  DiscordTeamChannelsPanel: (props: unknown) => {
    panel(props);
    return <p data-testid="discord-team-channels" />;
  },
}));
vi.mock('~/components/team/manage/TeamLeadershipAlert', () => ({
  TeamLeadershipAlert: () => null,
}));
vi.mock('~/components/team/manage/useTeamManagement', () => ({
  useCanEditCurrentTournament: () => true,
}));
vi.mock('~/components/team/searchTeams', () => ({
  SearchTeamsDropdown: () => <p data-testid="teamsSearchDropdown" />,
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

afterEach(cleanup);

it('no longer renders the Discord team channels panel', () => {
  useUserStore.setState({
    tournament: {
      pk: 7,
      organization_pk: 4,
      users: [],
      teams: [],
    } as unknown as TournamentType,
  });
  render(<TeamsTab />);
  expect(screen.getByTestId('teams-tab-actions')).toBeInTheDocument();
  expect(screen.queryByTestId('discord-team-channels')).toBeNull();
  expect(panel).not.toHaveBeenCalled();
});
