import { DiscordTeamChannelsPanel } from '~/features/discord-server-management/DiscordTeamChannelsPanel';
import {
  useServerManagement,
  useTournamentChannelContext,
} from '~/features/discord-server-management/queries';
import { DiscordLogSection } from './DiscordLogSection';

interface EventDiscordTabProps {
  event: {
    id: number;
    organization: number;
    tournament: number | null;
    timezone: string;
    can_manage_discord_channels: boolean;
  };
  isAdmin: boolean;
  guildId: string | null;
  canCheckPermissions: boolean;
}

function EventTeamChannels({ event }: Pick<EventDiscordTabProps, 'event'>) {
  const context = useTournamentChannelContext(event.tournament);
  const orgId = event.tournament
    ? context.data?.organization_pk
    : event.organization;
  const { data: config } = useServerManagement(orgId ?? 0, orgId != null);
  if (orgId == null) return null;
  return (
    <DiscordTeamChannelsPanel
      scope={
        event.tournament
          ? { kind: 'tournament', id: event.tournament }
          : { kind: 'event', id: event.id }
      }
      orgId={orgId}
      viewerIsOrgAdmin={config?.viewer.can_manage === true}
    />
  );
}

/** Event logs remain event-staff-only; channel managers can also enter this tab. */
export function EventDiscordTab({
  event,
  isAdmin,
  guildId,
  canCheckPermissions,
}: EventDiscordTabProps) {
  return (
    <div className="flex flex-col gap-4">
      {event.can_manage_discord_channels && <EventTeamChannels event={event} />}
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
