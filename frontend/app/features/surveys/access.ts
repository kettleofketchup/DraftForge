import type { OrganizationType } from '~/components/organization/schemas';
import {
  useIsOrganizationAdmin,
  useIsOrganizationStaff,
} from '~/hooks/usePermissions';
import { useUserStore } from '~/store/userStore';
export interface SurveyAccess {
  orgId: number;
  viewerPk: number | null;
  canRead: boolean;
  canManage: boolean;
}
export function useSurveyAccess(
  org: OrganizationType | null | undefined,
  expectedOrgId: number | null | undefined = org?.pk,
): SurveyAccess {
  const viewerPk = useUserStore((s) => s.currentUser?.pk ?? null);
  const hydrated = useUserStore((s) => s.hasHydrated);
  const status = useUserStore((s) => s.currentUserStatus);
  const admin = useIsOrganizationAdmin(org);
  const staff = useIsOrganizationStaff(org);
  const settled =
    hydrated &&
    status === 'resolved' &&
    !!org &&
    org.pk === expectedOrgId &&
    viewerPk !== null &&
    org.members_viewer_pk === viewerPk;
  return {
    orgId: org?.pk ?? 0,
    viewerPk,
    canRead: settled && staff,
    canManage: settled && admin,
  };
}
