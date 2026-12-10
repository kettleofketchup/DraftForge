import { ServerCog } from 'lucide-react';
import type { OrganizationType } from '~/components/organization/schemas';
import type { OrgSettingsSection } from '~/components/organization/tabs/orgSettings/sections';
import { useUserStore } from '~/store/userStore';
import { useServerManagementSection } from './ServerManagementSection';

export const SERVER_MANAGEMENT_SECTION_ID = 'discord-server-management';

/** Visibility only; the config response controls editing. */
export function useServerManagementVisible(
  org: OrganizationType | undefined,
): boolean {
  const viewer = useUserStore((state) => state.currentUser);
  if (!viewer?.pk || !org) return false;
  const pk = viewer.pk;
  const rosterAdmin =
    org.owner_id === pk ||
    org.owner?.pk === pk ||
    org.admin_ids?.includes(pk) ||
    org.admins?.some((admin) => admin.pk === pk);
  if (rosterAdmin || viewer.is_staff || viewer.is_superuser) return true;
  const rosterStaff =
    org.staff_ids?.includes(pk) || org.staff?.some((staff) => staff.pk === pk);
  return (
    !!rosterStaff &&
    (org.discord_management_state === 'enabled' ||
      org.discord_management_state === 'revoking')
  );
}

export const DISCORD_SETTINGS_SECTIONS: readonly OrgSettingsSection[] = [
  {
    id: SERVER_MANAGEMENT_SECTION_ID,
    label: 'Server management',
    icon: ServerCog,
    keywords: ['roles', 'categories', 'permissions', 'sync'],
    group: 'Discord',
    useSection: useServerManagementSection,
    useVisible: useServerManagementVisible,
  },
];
