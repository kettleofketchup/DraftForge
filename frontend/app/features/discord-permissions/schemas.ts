import type { ManagementChecksRequest } from '~/features/discord-server-management/api.generated';
import type {
  PermissionChecksRequest,
  PermissionCheckResult as ServerPermissionCheckResult,
} from './api.generated';
export * from './api.generated';
export type PermissionCheckResult = ServerPermissionCheckResult & {
  expired?: boolean;
};

export type PermissionScope = (
  | { kind: 'org'; orgId: number }
  | { kind: 'event'; eventId: number }
  | { kind: 'org-management'; orgId: number }
  | { kind: 'league-season'; leagueId: number }
) & { guildId: string | null };
export type ManagementDraft = Partial<Omit<ManagementChecksRequest, 'refresh'>>;
export type CheckDescriptor = PermissionChecksRequest['checks'][number];

export function isExpired(result: PermissionCheckResult, now: Date): boolean {
  if (result.expired) return true;
  if (!result.expires_at) return result.status === 'verified';
  const expiry = Date.parse(result.expires_at);
  return !Number.isFinite(expiry) || expiry <= now.getTime();
}
