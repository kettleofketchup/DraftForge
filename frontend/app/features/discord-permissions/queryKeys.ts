import type {
  CheckDescriptor,
  ManagementDraft,
  PermissionScope,
} from './schemas';

export function normalizeDescriptors(
  descriptors: CheckDescriptor[],
): CheckDescriptor[] {
  return descriptors
    .map((d) => ({ ...d, role_ids: [...(d.role_ids ?? [])].sort() }))
    .sort((a, b) => a.key.localeCompare(b.key));
}

export const discordPermissionKeys = {
  all: ['discordPermissions'] as const,
  scope: (viewerPk: number, scope: PermissionScope) =>
    ['discordPermissions', viewerPk, scope] as const,
  draft: (
    viewerPk: number,
    scope: PermissionScope,
    descriptors: CheckDescriptor[],
  ) =>
    [
      ...discordPermissionKeys.scope(viewerPk, scope),
      'draft',
      normalizeDescriptors(descriptors),
    ] as const,
  managementScope: (viewerPk: number, orgId: number, guildId: string | null) =>
    discordPermissionKeys.scope(viewerPk, {
      kind: 'org-management',
      orgId,
      guildId,
    }),
  management: (
    viewerPk: number,
    orgId: number,
    guildId: string | null,
    draft: ManagementDraft | null,
  ) =>
    [
      ...discordPermissionKeys.managementScope(viewerPk, orgId, guildId),
      'management',
      draft,
    ] as const,
  saved: (viewerPk: number, eventId: number, guildId: string | null) =>
    [
      ...discordPermissionKeys.scope(viewerPk, {
        kind: 'event',
        eventId,
        guildId,
      }),
      'saved',
    ] as const,
};
