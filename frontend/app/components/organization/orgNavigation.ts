import {
  BadgeCheck,
  Calendar,
  ClipboardList,
  LockKeyhole,
  Megaphone,
  MessageSquareText,
  Trophy,
  Users,
} from 'lucide-react';
import type { ComponentType } from 'react';
import type { OrgSettingsEntry } from '~/components/organization/tabs/orgSettings/catalog';
import {
  matchesSearch,
  searchTerms,
} from '~/components/patterns/navigationSearch';
import { isStandingTabValue } from '~/features/standing/visibleTracks';

export interface OrgSectionDescriptor {
  value: string;
  label: string;
  icon?: ComponentType<{ className?: string }>;
  keywords: readonly string[];
  count?: number | string;
  pendingCount?: number;
  group?: 'Site administration';
}

export interface OrgNavigationInput {
  leaguesCount: number;
  eventsCount: number;
  userCountDisplay: number | string;
  canViewMembers: boolean;
  standingTabs: readonly {
    value: string;
    label: string;
    icon?: OrgSectionDescriptor['icon'];
  }[];
  canUsePromotion: boolean;
  canViewClaims: boolean;
  canReviewMmr: boolean;
  canViewSurveys?: boolean;
  mmrPendingCount: number;
  pendingClaimsCount?: number;
  canManageFeatures?: boolean;
}

const standingKeywords: Record<string, readonly string[]> = {
  contributions: ['contributions', 'points', 'entries'],
  conduct: ['conduct', 'attendance'],
  leadership: ['leadership', 'captains'],
};

export function buildOrgSections(
  input: OrgNavigationInput,
): OrgSectionDescriptor[] {
  const sections: OrgSectionDescriptor[] = [
    {
      value: 'leagues',
      label: 'Leagues',
      icon: Trophy,
      keywords: ['league', 'competition'],
      count: input.leaguesCount,
    },
    {
      value: 'events',
      label: 'Events',
      icon: Calendar,
      keywords: ['event', 'schedule', 'repeating'],
      count: input.eventsCount,
    },
  ];
  if (input.canViewMembers)
    sections.push({
      value: 'users',
      label: 'Users',
      icon: Users,
      keywords: ['users', 'members', 'roster'],
      count: input.userCountDisplay,
    });
  for (const tab of input.standingTabs) {
    if (isStandingTabValue(tab.value))
      sections.push({
        ...tab,
        keywords: standingKeywords[tab.value] ?? [tab.value],
      });
  }
  if (input.canUsePromotion)
    sections.push({
      value: 'promotion',
      label: 'Promotion',
      icon: Megaphone,
      keywords: ['promotion', 'promote'],
    });
  if (input.canViewClaims)
    sections.push({
      value: 'claims',
      label: 'Claims',
      icon: ClipboardList,
      keywords: ['claims', 'signup', 'review'],
      pendingCount: input.pendingClaimsCount,
    });
  if (input.canViewSurveys)
    sections.push({
      value: 'surveys',
      label: 'Survey results',
      icon: MessageSquareText,
      keywords: ['surveys', 'feedback', 'results', 'responses'],
    });
  if (input.canReviewMmr)
    sections.push({
      value: 'mmr-requests',
      label: 'MMR requests',
      icon: BadgeCheck,
      keywords: ['mmr', 'rating', 'requests', 'review'],
      pendingCount: input.mmrPendingCount,
    });
  if (input.canManageFeatures)
    sections.push({
      value: 'locked-features',
      label: 'Locked features',
      icon: LockKeyhole,
      keywords: ['locked', 'unlock', 'features', 'site admin'],
      group: 'Site administration',
    });
  return sections;
}

export function filterOrgSections(
  sections: readonly OrgSectionDescriptor[],
  query: string,
  activeValue: string,
): { matches: OrgSectionDescriptor[]; desktopItems: OrgSectionDescriptor[] } {
  const terms = searchTerms(query);
  const matches = sections.filter((section) =>
    matchesSearch([section.label, ...section.keywords].join(' '), terms),
  );
  return {
    matches,
    desktopItems: sections.filter(
      (section) => section.value === activeValue || matches.includes(section),
    ),
  };
}

const SETTINGS_KEYWORDS = 'org organization settings configure preferences';

/** The settings entry shows while browsing or when it or any section matches. */
export function filterOrgSettings(
  entries: readonly OrgSettingsEntry[],
  query: string,
): { showEntry: boolean; matches: OrgSettingsEntry[] } {
  const terms = searchTerms(query);
  if (terms.length === 0) return { showEntry: true, matches: [] };
  const matches = entries.filter((entry) =>
    matchesSearch(
      [entry.label, entry.group, ...entry.keywords].join(' '),
      terms,
    ),
  );
  return {
    showEntry: matches.length > 0 || matchesSearch(SETTINGS_KEYWORDS, terms),
    matches,
  };
}
