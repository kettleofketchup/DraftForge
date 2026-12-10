// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { EventDiscordTab } from '../EventDiscordTab';

const panel = vi.hoisted(() => vi.fn());
vi.mock('~/features/discord-team-channels/DiscordTeamChannelsPanel', () => ({
  DiscordTeamChannelsPanel: (props: unknown) => {
    panel(props);
    return <div data-testid="panel" />;
  },
}));
vi.mock('../DiscordLogSection', () => ({
  DiscordLogSection: () => <div data-testid="event-discord-log" />,
}));

afterEach(cleanup);

const event = {
  id: 3,
  organization: 4,
  timezone: 'UTC',
  can_manage_discord_channels: true,
};

it('lets a channel manager without event admin see only the channel panel', () => {
  render(
    <EventDiscordTab
      event={event}
      isAdmin={false}
      guildId={null}
      canCheckPermissions={false}
    />,
  );
  expect(panel).toHaveBeenCalledWith({
    scope: { kind: 'event', id: 3 },
    orgId: 4,
    canManage: true,
  });
  expect(screen.queryByTestId('event-discord-log')).not.toBeInTheDocument();
});

it('keeps the Discord log for event admins and never assumes channel access', () => {
  render(
    <EventDiscordTab
      event={{ ...event, can_manage_discord_channels: undefined }}
      isAdmin
      guildId="1"
      canCheckPermissions
    />,
  );
  expect(panel).toHaveBeenLastCalledWith(
    expect.objectContaining({ canManage: false }),
  );
  expect(screen.getByTestId('event-discord-log')).toBeInTheDocument();
});
