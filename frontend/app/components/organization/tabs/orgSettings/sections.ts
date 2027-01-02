import {
  Archive,
  ClipboardCheck,
  Crown,
  KeyRound,
  Palette,
  UserCog,
  type LucideIcon,
} from 'lucide-react';
import type { ReactNode, RefObject } from 'react';
import type { OrganizationType } from '~/components/organization/schemas';
import type { SettingsDialogHandle } from '~/components/patterns/SettingsDialog';
import type { SettingsFormUnit } from '~/components/patterns/settingsSaveBar';
import { DISCORD_SETTINGS_SECTIONS } from '~/features/discord-server-management/access';
import { leadershipAccess } from '~/features/leadership/access';
import { useOrgFeatureAccess } from '~/features/org-features';
import { useAppearanceSection } from '~/features/org-theme/useAppearanceSection';
import { useSurveySettingsSection } from '~/features/surveys/components/SurveySettingsSection';
import { useIsOrganizationAdmin } from '~/hooks/usePermissions';
import { useApiAccessSection } from './ApiAccessSection';
import { useConductSection } from './ConductSection';
import { useLeadershipSection } from './LeadershipSection';
import { useSignupRecordsRetentionSection } from './SignupRecordsRetentionSection';
import { useStaffPlacementSection } from './StaffPlacementSection';

export interface OrgSettingsSection {
  id: string;
  label: string;
  icon: LucideIcon;
  /** Extra search terms for the settings sidebar. */
  keywords?: string[];
  group: string;
  useSection: (
    organizationId: number,
    enabled: boolean,
    sectionsRef: RefObject<SettingsDialogHandle<string> | null>,
  ) => { content: ReactNode; unit?: SettingsFormUnit };
  useVisible: (org: OrganizationType | undefined) => boolean;
}

export function useCanManageConduct(
  org: OrganizationType | undefined,
): boolean {
  return useOrgFeatureAccess(org).canManageConduct;
}

export function useCanManageLeadership(
  org: OrganizationType | undefined,
): boolean {
  return leadershipAccess(useOrgFeatureAccess(org)).canManage;
}

export function useCanUseApiTokens(org: OrganizationType | undefined): boolean {
  return useOrgFeatureAccess(org).canUseApiTokens;
}

export const ORG_SETTINGS_SECTIONS: readonly OrgSettingsSection[] = [
  {
    id: 'appearance',
    label: 'Appearance',
    icon: Palette,
    keywords: ['theme', 'colour', 'color', 'font', 'brand', 'design'],
    group: 'Organization',
    useSection: useAppearanceSection,
    useVisible: useIsOrganizationAdmin,
  },
  {
    id: 'staff-placement',
    label: 'Staff placement',
    icon: UserCog,
    keywords: ['staff', 'override', 'policy', 'codes'],
    group: 'Organization',
    useSection: useStaffPlacementSection,
    useVisible: useIsOrganizationAdmin,
  },
  {
    id: 'signup-records',
    label: 'Sign-up records',
    icon: Archive,
    keywords: ['retention', 'records', 'purge', 'rsvp', 'sign-up'],
    group: 'Organization',
    useSection: useSignupRecordsRetentionSection,
    useVisible: useIsOrganizationAdmin,
  },
  {
    id: 'conduct',
    label: 'Conduct',
    icon: ClipboardCheck,
    keywords: [
      'attendance',
      'no-show',
      'late cancel',
      'enforcement',
      'show rate',
    ],
    group: 'Organization',
    useSection: useConductSection,
    useVisible: useCanManageConduct,
  },
  {
    id: 'leadership',
    label: 'Leadership',
    icon: Crown,
    keywords: ['captain', 'traits', 'review window', 'rating', 'points'],
    group: 'Organization',
    useSection: useLeadershipSection,
    useVisible: useCanManageLeadership,
  },
  {
    id: 'surveys',
    label: 'Post-event surveys',
    icon: ClipboardCheck,
    keywords: ['feedback', 'survey', 'questions', 'responses'],
    group: 'Organization',
    useSection: useSurveySettingsSection,
    useVisible: useIsOrganizationAdmin,
  },
  {
    id: 'api-access',
    label: 'API connections',
    icon: KeyRound,
    keywords: [
      'api',
      'access',
      'connection',
      'key',
      'pull',
      'push',
      'token',
      'mmr',
      'sync',
      'rate limit',
      'promotion',
      'adaptor',
      'contact',
    ],
    group: 'Organization',
    useSection: useApiAccessSection,
    useVisible: useCanUseApiTokens,
  },
  ...DISCORD_SETTINGS_SECTIONS,
];
