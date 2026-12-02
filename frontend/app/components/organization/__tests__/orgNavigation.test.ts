import { Crown } from 'lucide-react';
import { describe, expect, it } from 'vitest';
import {
  buildOrgSections,
  filterOrgSections,
  type OrgNavigationInput,
} from '../orgNavigation';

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
  it('lists staff survey results after claims and before MMR requests', () => {
    const sections = buildOrgSections({ ...input, canViewSurveys: true });
    expect(sections.map((s) => s.value).slice(-3)).toEqual([
      'claims',
      'surveys',
      'mmr-requests',
    ]);
    expect(
      filterOrgSections(sections, 'feedback', 'leagues').matches.map(
        (s) => s.value,
      ),
    ).toEqual(['surveys']);
    expect(buildOrgSections(input).map((s) => s.value)).not.toContain(
      'surveys',
    );
  });
  it.each([
    'canViewMembers',
    'canUsePromotion',
    'canViewClaims',
    'canReviewMmr',
  ] as const)('honors gate %s', (gate) => {
    const values = {
      canViewMembers: 'users',
      canUsePromotion: 'promotion',
      canViewClaims: 'claims',
      canReviewMmr: 'mmr-requests',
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
