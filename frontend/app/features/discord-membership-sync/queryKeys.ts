export const membershipSyncKeys = {
  all: ['discord-membership-sync'] as const,
  status: (orgId: number, viewerPk: number | null) =>
    [...membershipSyncKeys.all, orgId, viewerPk] as const,
};
