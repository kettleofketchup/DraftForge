// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
  panel: vi.fn(),
  context: vi.fn(),
  config: vi.fn(),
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
vi.mock('../DiscordLogSection', () => ({
  DiscordLogSection: () => <div data-testid="event-discord-log" />,
}));

vi.mock('~/features/discord-server-management/queries', () => ({
  useTournamentChannelContext: mocks.context,
  useServerManagement: mocks.config,
}));

import { EventDiscordTab } from '../EventDiscordTab';

const base = {
  id: 30,
  organization: 4,
  tournament: null,
  timezone: 'UTC',
  can_manage_discord_channels: true,
};
function mount(
  event: Partial<Omit<typeof base, 'tournament'>> & {
    tournament?: number | null;
  } = {},
  isAdmin = true,
) {
  return render(
    <EventDiscordTab
      event={{ ...base, ...event }}
      isAdmin={isAdmin}
      guildId="100000000000000001"
      canCheckPermissions
    />,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.context.mockReturnValue({ data: { organization_pk: 4 } });
  mocks.config.mockReturnValue({ data: { viewer: { can_manage: false } } });
});
afterEach(cleanup);

describe('EventDiscordTab', () => {
  it('shows event-scoped channels to org staff who can manage the event', () => {
    mount();
    expect(screen.getByTestId('discord-team-channels')).toBeInTheDocument();
    expect(mocks.panel).toHaveBeenCalledWith({
      scope: { kind: 'event', id: 30 },
      orgId: 4,
      viewerIsOrgAdmin: false,
    });
    expect(screen.getByTestId('event-discord-log')).toBeInTheDocument();
  });

  it('binds an event with a tournament to the tournament channels', () => {
    mount({ tournament: 77 });
    expect(mocks.panel).toHaveBeenCalledWith(
      expect.objectContaining({ scope: { kind: 'tournament', id: 77 } }),
    );
  });

  it('omits channel controls when the viewer cannot manage channels', () => {
    mount({ can_manage_discord_channels: false });
    expect(
      screen.queryByTestId('discord-team-channels'),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId('event-discord-log')).toBeInTheDocument();
  });

  it('keeps event logs staff-only for a tournament channel manager', () => {
    mount({ tournament: 77 }, false);
    expect(screen.getByTestId('discord-team-channels')).toBeInTheDocument();
    expect(screen.queryByTestId('event-discord-log')).not.toBeInTheDocument();
  });
});

it('uses the tournament owning org for the management link and admin guidance', () => {
  mocks.context.mockReturnValue({ data: { organization_pk: 9 } });
  mocks.config.mockImplementation((id: number) => ({
    data: { viewer: { can_manage: id === 9 } },
  }));
  mount({ tournament: 77 });
  expect(mocks.panel).toHaveBeenCalledWith({
    scope: { kind: 'tournament', id: 77 },
    orgId: 9,
    viewerIsOrgAdmin: true,
  });
});

it('waits for tournament ownership before rendering linked-event controls', () => {
  mocks.context.mockReturnValue({ data: undefined });
  mount({ tournament: 77 });
  expect(screen.queryByTestId('discord-team-channels')).not.toBeInTheDocument();
});
