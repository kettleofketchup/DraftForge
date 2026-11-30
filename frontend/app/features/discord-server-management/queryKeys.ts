import type { QueryClient } from '@tanstack/react-query';
import { discordPermissionKeys } from '~/features/discord-permissions/queryKeys';
import type { TeamChannelScopeKind } from './schemas';

const ALL = ['discordServerManagement'] as const;

export const serverManagementKeys = {
  all: ALL,
  tournamentContext: (id: number) => [...ALL, 'tournamentContext', id] as const,
  configs: (orgId: number) => [...ALL, 'config', orgId] as const,
  config: (orgId: number, viewerPk: number) =>
    [...ALL, 'config', orgId, viewerPk] as const,
  teamChannelsScope: (scope: TeamChannelScopeKind, id: number) =>
    [...ALL, 'teamChannels', scope, id] as const,
  teamChannels: (scope: TeamChannelScopeKind, id: number, viewerPk: number) =>
    [...ALL, 'teamChannels', scope, id, viewerPk] as const,
  job: (jobId: string) => [...ALL, 'job', jobId] as const,
};

export function isManagementChecksKey(
  key: readonly unknown[],
  orgId: number,
): boolean {
  if (key[0] !== discordPermissionKeys.all[0]) return false;
  const scope = key[2];
  return (
    typeof scope === 'object' &&
    scope !== null &&
    (scope as { kind?: unknown }).kind === 'org-management' &&
    (scope as { orgId?: unknown }).orgId === orgId
  );
}

export function invalidateManagementChecks(
  qc: QueryClient,
  orgId: number,
): Promise<void> {
  return qc.invalidateQueries({
    queryKey: discordPermissionKeys.all,
    predicate: (query) => isManagementChecksKey(query.queryKey, orgId),
  });
}
