import { DiscordTeamChannelsPanel } from '~/features/discord-team-channels/DiscordTeamChannelsPanel';
import { DiscordLogSection } from './DiscordLogSection';

interface EventDiscordTabProps {
  event: {
    id: number;
    organization: number;
    timezone: string;
    can_manage_discord_channels?: boolean;
  };
  isAdmin: boolean;
  guildId: string | null;
  canCheckPermissions: boolean;
}

export function EventDiscordTab({
  event,
  isAdmin,
  guildId,
  canCheckPermissions,
}: EventDiscordTabProps) {
  return (
    <div className="flex flex-col gap-4">
      <DiscordTeamChannelsPanel
        scope={{ kind: 'event', id: event.id }}
        orgId={event.organization}
        canManage={event.can_manage_discord_channels ?? false}
      />
      {isAdmin && (
        <DiscordLogSection
          eventId={event.id}
          guildId={guildId}
          canCheckPermissions={canCheckPermissions}
          isAdmin={isAdmin}
          eventTimezone={event.timezone}
        />
      )}
    </div>
  );
}
