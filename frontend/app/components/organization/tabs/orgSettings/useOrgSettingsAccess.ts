import type { OrganizationType } from '~/components/organization/schemas';
import {
  useIsOrganizationAdmin,
  useIsOrganizationStaff,
} from '~/hooks/usePermissions';
import { useUserStore } from '~/store/userStore';
import { ORG_SETTINGS_SECTIONS } from './sections';

export interface OrgSettingsAccess {
  settled: boolean;
  /** Org admins and above, or staff with a visible section, once the org payload matches the current viewer. */
  canOpen: boolean;
  /** Org admins and above: the profile, Admin Team and defaults sections are theirs only. */
  isAdmin: boolean;
  visibleSectionIds: string[];
}

export function useOrgSettingsAccess(
  org: OrganizationType | undefined,
): OrgSettingsAccess {
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const isOrgAdmin = useIsOrganizationAdmin(org);
  const isOrgStaff = useIsOrganizationStaff(org);
  const settled =
    org?.members_viewer_pk !== undefined && org.members_viewer_pk === viewerPk;
  const visibility = ORG_SETTINGS_SECTIONS.map((section) => ({
    id: section.id,
    visible: section.useVisible(org),
  }));
  const visibleSectionIds = settled
    ? visibility.filter((s) => s.visible).map((s) => s.id)
    : [];
  const isAdmin = settled && isOrgAdmin;
  return {
    settled,
    canOpen: isAdmin || (settled && isOrgStaff && visibleSectionIds.length > 0),
    isAdmin,
    visibleSectionIds,
  };
}
