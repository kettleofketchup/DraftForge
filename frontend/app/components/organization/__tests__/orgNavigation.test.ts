import { Crown } from 'lucide-react';
import { describe, expect, it } from 'vitest';
import {
  buildOrgSections,
  filterOrgSections,
  filterOrgSettings,
  type OrgNavigationInput,
} from '../orgNavigation';
import { buildOrgSettingsCatalog } from '../tabs/orgSettings/catalog';

const input: OrgNavigationInput = {
  leaguesCount: 2,
  eventsCount: 3,
  userCountDisplay: '…',
  canViewMembers: true,
  standingTabs: [
    { value: 'leadership', label: 'Captain honors', icon: Crown },
    { value: 'contributions', label: 'Community effort' },
    { value: 'conduct', label: 'Reliability' },
    { value: 'unknown', label: 'Hidden' },
  ],
  canUsePromotion: true,
  canViewClaims: true,
  canReviewMmr: true,
  canViewSurveys: true,
  mmrPendingCount: 7,
  pendingClaimsCount: 4,
};
describe('authorized organization sections', () => {
  it('only includes searchable site administration for site admins', () => {
    expect(
      buildOrgSections(input).some((s) => s.value === 'locked-features'),
    ).toBe(false);
    const sections = buildOrgSections({ ...input, canManageFeatures: true });
    expect(sections.at(-1)).toMatchObject({
      value: 'locked-features',
      group: 'Site administration',
    });
    expect(
      filterOrgSections(sections, 'unlock', 'leagues').matches.map(
        (s) => s.value,
      ),
    ).toEqual(['locked-features']);
  });
  it('orders sections and preserves dynamic labels icons and counts', () => {
    const sections = buildOrgSections(input);
    expect(sections.map((s) => s.value)).toEqual([
      'leagues',
      'events',
      'users',
      'leadership',
      'contributions',
      'conduct',
      'promotion',
      'claims',
      'surveys',
      'mmr-requests',
    ]);
    expect(sections.find((s) => s.value === 'users')?.count).toBe('…');
    expect(sections.find((s) => s.value === 'leadership')).toMatchObject({
      label: 'Captain honors',
      icon: Crown,
    });
    expect(sections.find((s) => s.value === 'claims')?.pendingCount).toBe(4);
    expect(sections.find((s) => s.value === 'mmr-requests')?.pendingCount).toBe(
      7,
    );
  });
  it.each([
    'canViewMembers',
    'canUsePromotion',
    'canViewClaims',
    'canReviewMmr',
    'canViewSurveys',
  ] as const)('honors gate %s', (gate) => {
    const values = {
      canViewMembers: 'users',
      canUsePromotion: 'promotion',
      canViewClaims: 'claims',
      canReviewMmr: 'mmr-requests',
      canViewSurveys: 'surveys',
    };
    expect(
      buildOrgSections({ ...input, [gate]: false }).map((s) => s.value),
    ).not.toContain(values[gate]);
  });
  it('matches keywords and stable standing values but not badges', () => {
    const sections = buildOrgSections(input);
    expect(
      filterOrgSections(sections, '  MeMBers roster ', 'events').matches.map(
        (s) => s.value,
      ),
    ).toEqual(['users']);
    expect(
      filterOrgSections(sections, 'points', 'events').matches.map(
        (s) => s.value,
      ),
    ).toEqual(['contributions']);
    expect(
      filterOrgSections(sections, 'feedback', 'events').matches.map(
        (s) => s.value,
      ),
    ).toEqual(['surveys']);
    expect(
      filterOrgSections(sections, 'leadership', 'events').matches.map(
        (s) => s.value,
      ),
    ).toEqual(['leadership']);
    expect(filterOrgSections(sections, '7', 'events').matches).toEqual([]);
  });
  it('retains only authorized active items without counting them as matches', () => {
    const sections = buildOrgSections(input);
    expect(
      filterOrgSections(sections, 'members', 'events').desktopItems.map(
        (s) => s.value,
      ),
    ).toEqual(['events', 'users']);
    const revoked = buildOrgSections({ ...input, canViewMembers: false });
    expect(filterOrgSections(revoked, 'members', 'users')).toEqual({
      matches: [],
      desktopItems: [],
    });
    expect(filterOrgSections(sections, 'missing', 'unknown')).toEqual({
      matches: [],
      desktopItems: [],
    });
  });
});

describe('organization settings search', () => {
  const entries = buildOrgSettingsCatalog([], true);

  it('shows only the entry while browsing', () => {
    expect(filterOrgSettings(entries, '  ')).toEqual({
      showEntry: true,
      matches: [],
    });
  });

  it('matches section labels, groups and keywords', () => {
    expect(
      filterOrgSettings(entries, 'discord').matches.map((e) => e.value),
    ).toEqual(['discord', 'defaults-discord']);
    expect(
      filterOrgSettings(entries, 'event defaults ready').matches.map(
        (e) => e.value,
      ),
    ).toEqual(['defaults-ready']);
    expect(filterOrgSettings(entries, 'promoter').matches[0].value).toBe(
      'admins',
    );
  });

  it('keeps the entry for a settings query with no section match', () => {
    expect(filterOrgSettings(entries, 'settings')).toEqual({
      showEntry: true,
      matches: [],
    });
    expect(filterOrgSettings(entries, 'zzz').showEntry).toBe(false);
  });

  it('includes registered sections only when visible', () => {
    const ids = (visible: string[]) =>
      buildOrgSettingsCatalog(visible, true).map((e) => e.value);
    expect(ids([])).not.toContain('conduct');
    expect(ids(['conduct'])).toContain('conduct');
  });

  it('limits staff to their visible registered sections', () => {
    expect(
      buildOrgSettingsCatalog(['conduct'], false).map((e) => e.value),
    ).toEqual(['conduct']);
    expect(buildOrgSettingsCatalog([], false)).toEqual([]);
  });
});
