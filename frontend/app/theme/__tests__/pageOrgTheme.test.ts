import { describe, expect, it } from 'vitest';

import type { PageOrg } from '../pageOrg';
import {
  loaderEntity,
  loaderOrgTheme,
  resolvePageOrgTheme,
} from '../pageOrgTheme';
import type { OrgThemeConfig } from '../types';

const theme = (base: OrgThemeConfig['base']): OrgThemeConfig => ({
  base,
  primary: null,
  accent: null,
  background_tint: null,
  radius: null,
  heading_font: null,
});
const CACHED = theme('aegis');
const LOADED = theme('tidal');
const HELD = theme('slate');
const A = 11;
const B = 22;
const onA: PageOrg = { status: 'known', orgId: A };
const none: PageOrg = { status: 'none', orgId: null };
const pending: PageOrg = { status: 'pending', orgId: null };

const nothing = {
  pageOrg: onA,
  cached: undefined,
  loader: undefined,
  failed: false,
  held: HELD,
  holdExpired: false,
};
const fromA = { orgPk: A, theme: LOADED };

describe('resolvePageOrgTheme', () => {
  it('1: a page without an organization has none, whatever else is there', () => {
    expect(
      resolvePageOrgTheme({
        ...nothing,
        pageOrg: none,
        cached: CACHED,
        loader: fromA,
      }),
    ).toBeNull();
  });

  it('2: cached data wins over the loader, also when it says "no theme"', () => {
    const input = { ...nothing, loader: fromA };
    expect(resolvePageOrgTheme({ ...input, cached: CACHED })).toBe(CACHED);
    expect(resolvePageOrgTheme({ ...input, cached: null })).toBeNull();
  });

  it('2: a failed refetch keeps the cached theme', () => {
    expect(
      resolvePageOrgTheme({ ...nothing, cached: CACHED, failed: true }),
    ).toBe(CACHED);
  });

  it('3: the loader theme of the page organization is used', () => {
    expect(resolvePageOrgTheme({ ...nothing, loader: fromA })).toBe(LOADED);
    expect(
      resolvePageOrgTheme({ ...nothing, loader: fromA, failed: true }),
    ).toBe(LOADED);
  });

  it('3: null in the loader is "no theme"; no loader theme is "unknown"', () => {
    expect(
      resolvePageOrgTheme({ ...nothing, loader: { orgPk: A, theme: null } }),
    ).toBeNull();
    expect(resolvePageOrgTheme(nothing)).toBe(HELD);
  });

  it('3: the loader theme of A is never used for B', () => {
    const onB = {
      ...nothing,
      pageOrg: { status: 'known', orgId: B } as const,
      loader: fromA,
    };
    expect(resolvePageOrgTheme(onB)).toBe(HELD);
    expect(resolvePageOrgTheme({ ...onB, holdExpired: true })).toBeNull();
  });

  it('4: a failed request gives none, not the held theme', () => {
    expect(resolvePageOrgTheme({ ...nothing, failed: true })).toBeNull();
  });

  it('5: a pending page and an unknown theme keep the held theme', () => {
    expect(resolvePageOrgTheme({ ...nothing, pageOrg: pending })).toBe(HELD);
    expect(resolvePageOrgTheme(nothing)).toBe(HELD);
    expect(resolvePageOrgTheme({ ...nothing, held: null })).toBeNull();
  });

  it('6: none once the hold has expired', () => {
    expect(resolvePageOrgTheme({ ...nothing, holdExpired: true })).toBeNull();
    expect(
      resolvePageOrgTheme({ ...nothing, pageOrg: pending, holdExpired: true }),
    ).toBeNull();
  });
});

describe('loaderOrgTheme', () => {
  it('reads the server payload', () => {
    expect(loaderOrgTheme({ org_pk: A, org_theme: LOADED })).toEqual({
      ...fromA,
      usable: true,
    });
    expect(loaderOrgTheme({ org_pk: null, org_theme: null })).toEqual({
      orgPk: null,
      theme: null,
      usable: true,
    });
  });

  it.each([null, undefined, 'text', { pk: 7, organization_pk: A }])(
    'does not know from %j',
    (entity) => expect(loaderOrgTheme(entity)).toBeUndefined(),
  );

  it('marks a theme this build cannot show', () => {
    expect(
      loaderOrgTheme({ org_pk: A, org_theme: { base: 'no-such-theme' } }),
    ).toEqual({ orgPk: A, theme: null, usable: false });
  });
});

describe('loaderEntity', () => {
  const matches = [{ loaderData: { locale: 'en' } }, { loaderData: undefined }];

  it('finds the entity of the page kind', () => {
    const draft = { pk: 7 };
    expect(
      loaderEntity('herodraft', [...matches, { loaderData: { draft } }]),
    ).toBe(draft);
    expect(
      loaderEntity('series', [...matches, { loaderData: { repeater: null } }]),
    ).toBeNull();
  });

  it('is undefined while the loader has not answered', () => {
    expect(loaderEntity('series', matches)).toBeUndefined();
    expect(loaderEntity('activity', matches)).toBeUndefined();
  });
});
