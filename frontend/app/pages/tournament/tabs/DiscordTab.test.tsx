// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, expect, it, vi } from 'vitest';
import type { TournamentType } from '~/components/tournament/types';
import { useUserStore } from '~/store/userStore';
import { DiscordTab } from './DiscordTab';

const panel = vi.hoisted(() => vi.fn());
vi.mock(
  '~/features/discord-team-channels/DiscordTeamChannelsPanel',
  async (importOriginal) => ({
    ...(await importOriginal<object>()),
    DiscordTeamChannelsPanel: (props: unknown) => {
      panel(props);
      return <p data-testid="discord-team-channels" />;
    },
  }),
);

afterEach(cleanup);

function renderTab(organization_pk: number | null) {
  useUserStore.setState({
    tournament: { pk: 7, organization_pk } as unknown as TournamentType,
  });
  return render(
    <MemoryRouter>
      <DiscordTab />
    </MemoryRouter>,
  );
}

it('shows a header, the server-management link and the team channel controls', () => {
  renderTab(4);
  expect(screen.getByRole('heading', { name: 'Discord' })).toBeInTheDocument();
  expect(
    screen.getByTestId('tournament-discord-server-management-link'),
  ).toHaveAttribute(
    'href',
    '/organizations/4?settings=discord-server-management',
  );
  expect(screen.getByTestId('discord-team-channels')).toBeInTheDocument();
  expect(panel).toHaveBeenCalledWith({
    scope: { kind: 'tournament', id: 7 },
    orgId: 4,
    hideSettingsLink: true,
  });
});

it('keeps the server-management link a 44px touch target at every width', () => {
  renderTab(4);
  expect(screen.getByRole('link', { name: 'Server management' })).toHaveClass(
    'min-h-11',
    'sm:min-h-11',
  );
});

it('omits the server-management link without an organization', () => {
  renderTab(null);
  expect(
    screen.queryByTestId('tournament-discord-server-management-link'),
  ).toBeNull();
  expect(screen.getByTestId('discord-team-channels')).toBeInTheDocument();
});
