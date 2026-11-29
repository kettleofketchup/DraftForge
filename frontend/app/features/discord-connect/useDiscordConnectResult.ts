import { useQueryClient, type Query } from '@tanstack/react-query';
import { useEffect } from 'react';
import { toast } from 'sonner';
import { organizationQueryKey } from '~/components/organization/hooks/useOrganization';
import { invalidatePermissionChecks } from '~/features/discord-permissions/lifecycle';
import { useLatestSearchParams } from '~/hooks/useLatestSearchParams';
import { discordConnectKeys } from './queries';
import {
  DiscordConnectErrorSchema,
  InstallTierSchema,
  type DiscordConnectError,
} from './schemas';

const SERVER_MANAGEMENT_KEY = ['discordServerManagement'] as const;
const SERVER_MANAGEMENT_SECTION = 'discord-server-management';

const ERROR_MESSAGES: Record<DiscordConnectError, string> = {
  cancelled: 'Discord connection was cancelled.',
  expired: 'That Discord link expired. Start the connection again.',
  forbidden: 'Only organization admins can connect Discord.',
  invalid_server: 'Discord did not return a server. Try again.',
  bot_missing:
    "The DraftForge bot couldn't see that server. Add the bot and try again.",
  exchange_failed:
    "Discord didn't confirm which server the bot joined. Start the connection again.",
};

function isOrgManagementScope(orgId: number) {
  return (query: Query): boolean => {
    const scope: unknown = query.queryKey[2];
    return (
      typeof scope === 'object' &&
      scope !== null &&
      'kind' in scope &&
      scope.kind === 'org-management' &&
      'orgId' in scope &&
      scope.orgId === orgId
    );
  };
}

/**
 * Toast the `?discord=connected|error&reason=` result the install callback appends.
 * The callback is a full page load, so the toast waits a task for the Toaster to subscribe.
 */
export function useDiscordConnectResult(orgId?: number): void {
  const [searchParams, setSearchParams] = useLatestSearchParams();
  const queryClient = useQueryClient();
  const result = searchParams.get('discord');
  const reason = searchParams.get('reason');
  const tier = InstallTierSchema.safeParse(searchParams.get('tier')).data;
  const upgraded = result === 'connected' && tier === 'server_management';

  useEffect(() => {
    if (!result) return;
    if (upgraded) {
      setTimeout(() => toast.success('Server management granted'), 0);
      if (orgId != null) {
        void invalidatePermissionChecks(
          queryClient,
          { predicate: isOrgManagementScope(orgId) },
          'reset',
        );
        void queryClient.invalidateQueries({ queryKey: SERVER_MANAGEMENT_KEY });
        void queryClient.invalidateQueries({
          queryKey: organizationQueryKey(orgId),
        });
        void queryClient.invalidateQueries({
          queryKey: discordConnectKeys.botStatus(orgId),
        });
      }
    } else if (result === 'connected') {
      setTimeout(() => toast.success('Discord server connected'), 0);
      void invalidatePermissionChecks(queryClient, {}, 'remove').then(() => {
        if (orgId != null) {
          void queryClient.invalidateQueries({
            queryKey: organizationQueryKey(orgId),
          });
          void queryClient.invalidateQueries({
            queryKey: discordConnectKeys.botStatus(orgId),
          });
        }
      });
    } else {
      const parsed = DiscordConnectErrorSchema.safeParse(reason);
      const message = parsed.success
        ? ERROR_MESSAGES[parsed.data]
        : 'Could not connect Discord.';
      setTimeout(() => toast.error(message), 0);
    }
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete('discord');
        next.delete('reason');
        next.delete('tier');
        if (upgraded) next.set('settings', SERVER_MANAGEMENT_SECTION);
        return next;
      },
      { replace: true, preventScrollReset: true },
    );
  }, [result, reason, upgraded, orgId, queryClient, setSearchParams]);
}
