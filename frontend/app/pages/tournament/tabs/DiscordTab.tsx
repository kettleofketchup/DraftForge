import { ServerCog } from 'lucide-react';
import { Link } from 'react-router';
import { SecondaryButton } from '~/components/ui/buttons';
import {
  DiscordTeamChannelsPanel,
  SERVER_MANAGEMENT_SETTINGS,
  TOUCH_TARGET,
} from '~/features/discord-team-channels/DiscordTeamChannelsPanel';
import { useUserStore } from '~/store/userStore';

export function DiscordTab() {
  const tournament = useUserStore((state) => state.tournament);
  const orgId = tournament?.organization_pk;
  if (tournament?.pk == null) return null;
  return (
    <div className="container flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">Discord</h2>
          <p className="text-sm text-muted-foreground">
            Team voice channels for this tournament on the organization&apos;s
            Discord server.
          </p>
        </div>
        {orgId != null && (
          <SecondaryButton asChild className={TOUCH_TARGET}>
            <Link
              to={`/organizations/${orgId}?settings=${SERVER_MANAGEMENT_SETTINGS}`}
              data-testid="tournament-discord-server-management-link"
            >
              <ServerCog className="h-4 w-4" />
              Server management
            </Link>
          </SecondaryButton>
        )}
      </div>
      <DiscordTeamChannelsPanel
        scope={{ kind: 'tournament', id: tournament.pk }}
        orgId={orgId}
        hideSettingsLink
      />
    </div>
  );
}
