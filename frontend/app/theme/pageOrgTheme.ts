import { parseOrgTheme } from './orgTheme';
import type { PageKind, PageOrg } from './pageOrg';
import type { OrgThemeConfig } from './types';

/** How long a page may keep the look of the one before it while its own theme loads. */
export const HOLD_MS = 1500;

export interface LoaderOrgTheme {
  orgPk: number | null;
  theme: OrgThemeConfig | null;
  /** False when the server sent a theme this build cannot show. */
  usable: boolean;
}

interface KnownInput {
  pageOrg: PageOrg;
  cached: OrgThemeConfig | null | undefined;
  loader: Pick<LoaderOrgTheme, 'orgPk' | 'theme'> | undefined;
  failed: boolean;
}

/** `null` when the page has no organization theme, `undefined` while that is unknown. */
export function knownOrgTheme({
  pageOrg,
  cached,
  loader,
  failed,
}: KnownInput): OrgThemeConfig | null | undefined {
  if (pageOrg.status === 'none') return null;
  if (pageOrg.status === 'pending') return undefined;
  if (cached !== undefined) return cached;
  // The organization may have changed since the server made this HTML.
  if (loader && loader.orgPk === pageOrg.orgId) return loader.theme;
  return failed ? null : undefined;
}

export function resolvePageOrgTheme({
  held,
  holdExpired,
  ...input
}: KnownInput & {
  held: OrgThemeConfig | null;
  holdExpired: boolean;
}): OrgThemeConfig | null {
  const known = knownOrgTheme(input);
  if (known !== undefined) return known;
  return holdExpired ? null : held;
}

const LOADER_FIELD: Partial<Record<PageKind, string>> = {
  organization: 'organization',
  league: 'league',
  event: 'event',
  tournament: 'tournament',
  herodraft: 'draft',
  series: 'repeater',
};

/** The page's entity in the route's loader data; `undefined` while the loader has not answered. */
export function loaderEntity(
  kind: PageKind,
  matches: readonly { loaderData?: unknown }[],
): unknown {
  const field = LOADER_FIELD[kind];
  if (!field) return undefined;
  for (const { loaderData } of matches) {
    if (
      typeof loaderData === 'object' &&
      loaderData !== null &&
      field in loaderData
    )
      return (loaderData as Record<string, unknown>)[field];
  }
  return undefined;
}

/** `undefined` without an `org_theme` key: API entities and failed SSR requests do not know. */
export function loaderOrgTheme(entity: unknown): LoaderOrgTheme | undefined {
  if (typeof entity !== 'object' || entity === null) return undefined;
  if (!Object.hasOwn(entity, 'org_theme')) return undefined;
  const { org_pk, org_theme } = entity as {
    org_pk?: number | null;
    org_theme: unknown;
  };
  const theme = parseOrgTheme(org_theme);
  return {
    orgPk: org_pk ?? null,
    theme,
    usable: theme !== null || org_theme === null,
  };
}
