import { ShieldCheck } from 'lucide-react';
import type { ComponentType } from 'react';
import { EVENT_TAB_META } from '~/components/events/form/tabs';
import {
  ORG_DEFAULTS_GROUP,
  ORG_DEFAULTS_TABS,
} from '~/components/events/useOrgEventDefaultsSections';
import { ORG_SETTINGS_SECTIONS } from './sections';
import { ORG_PROFILE_SECTION_META } from './useOrgProfileSections';

export interface OrgSettingsEntry {
  value: string;
  label: string;
  icon?: ComponentType<{ className?: string }>;
  keywords: readonly string[];
  group: string;
}

export const ADMIN_TEAM_SECTION = {
  value: 'admins',
  label: 'Admin Team',
  icon: ShieldCheck,
  keywords: ['owner', 'admin', 'staff', 'promoter', 'roles'],
  group: 'Organization',
} satisfies OrgSettingsEntry;

/** Settings dialog sections the viewer can open, in dialog order. */
export function buildOrgSettingsCatalog(
  visibleSectionIds: readonly string[],
  isAdmin: boolean,
): OrgSettingsEntry[] {
  const registered = ORG_SETTINGS_SECTIONS.filter((s) =>
    visibleSectionIds.includes(s.id),
  ).map(({ id, label, icon, keywords, group }) => ({
    value: id,
    label,
    icon,
    keywords: keywords ?? [],
    group,
  }));
  if (!isAdmin) return registered;
  return [
    ...Object.entries(ORG_PROFILE_SECTION_META).map(([value, meta]) => ({
      value,
      ...meta,
    })),
    ADMIN_TEAM_SECTION,
    ...registered,
    ...ORG_DEFAULTS_TABS.map((tab) => ({
      value: `defaults-${tab}`,
      ...EVENT_TAB_META[tab],
      group: ORG_DEFAULTS_GROUP,
    })),
  ];
}
