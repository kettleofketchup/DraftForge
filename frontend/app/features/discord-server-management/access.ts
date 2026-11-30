import type { OrganizationType } from '~/components/organization/schemas';
import {
  useIsOrganizationAdmin,
  useIsOrganizationStaff,
} from '~/hooks/usePermissions';

export const SERVER_MANAGEMENT_SECTION_ID = 'discord-server-management';

/** Org admins always; other staff only once the org has turned management on. */
export function useServerManagementVisible(
  org: OrganizationType | undefined,
): boolean {
  const isAdmin = useIsOrganizationAdmin(org);
  const isStaff = useIsOrganizationStaff(org);
  if (isAdmin) return true;
  const state = org?.discord_management_state;
  return isStaff && (state === 'enabled' || state === 'revoking');
}
