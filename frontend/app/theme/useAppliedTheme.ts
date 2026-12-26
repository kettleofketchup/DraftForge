import type { QueryClient } from '@tanstack/react-query';
import {
  useCallback,
  useLayoutEffect,
  useMemo,
  useSyncExternalStore,
  type CSSProperties,
} from 'react';
import { useLocation, useMatches } from 'react-router';

import { orgThemeKey } from '~/features/org-theme/api';

import { activityOrgThemesAllowed } from './cookies';
import {
  heldOrgTheme,
  holdExpired,
  recordOrgTheme,
  setThemePreview,
  subscribeThemeInputs,
  themePreview,
  trackHold,
  viewerThemeInputs,
  type ViewerThemeInputs,
} from './inputs';
import {
  pageRefFor,
  resolvePageOrg,
  subscribePageOrgSources,
  type PageRef,
} from './pageOrg';
import {
  knownOrgTheme,
  loaderEntity,
  loaderOrgTheme,
  resolvePageOrgTheme,
  type LoaderOrgTheme,
} from './pageOrgTheme';
import type { ThemeId } from './registry';
import { resolveTheme } from './resolve';
import type { OrgThemeConfig, ResolvedTheme, ThemePreview } from './types';

interface ThemeInputs extends ViewerThemeInputs {
  preview?: ThemePreview;
  orgTheme: OrgThemeConfig | null;
  /** The page's organization; `null` while the viewer does not want its theme. */
  queryOrgId: number | null;
  orgId: number | null;
  /** The page's organization theme is not known yet. */
  waiting: boolean;
}

function browserInputs(
  page: PageRef,
  entity: unknown,
  loader: LoaderOrgTheme | undefined,
  client: QueryClient,
): ThemeInputs {
  const viewer = viewerThemeInputs();
  // The Activity's iframe has no page for the site's own switch.
  const orgThemesAllowed =
    page.kind === 'activity'
      ? activityOrgThemesAllowed()
      : viewer.orgThemesAllowed;
  const pageOrg = resolvePageOrg(page, entity, client);
  const { orgId } = pageOrg;
  const query =
    orgId === null
      ? undefined
      : client.getQueryState<OrgThemeConfig | null>(orgThemeKey(orgId));
  const known = {
    pageOrg,
    cached: query?.data,
    loader,
    failed: query?.status === 'error',
  };
  return {
    ...viewer,
    orgThemesAllowed,
    preview: themePreview(),
    orgTheme: resolvePageOrgTheme({
      ...known,
      held: heldOrgTheme(),
      holdExpired: holdExpired(page.key, orgId),
    }),
    orgId,
    queryOrgId: orgThemesAllowed ? orgId : null,
    waiting: knownOrgTheme(known) === undefined,
  };
}

/** The server and the hydrating render know no cookies; the head script has applied them. */
const serverInputs = (loader: LoaderOrgTheme | undefined): ThemeInputs => ({
  viewerTheme: null,
  orgThemesAllowed: true,
  orgTheme: loader?.theme ?? null,
  orgId: null,
  queryOrgId: null,
  waiting: false,
});

const getServerSnapshot = (): string => '';

/** The theme for `<html>`, and what `ThemeController` needs to keep it current. */
export function useAppliedTheme(client: QueryClient): {
  resolved: ResolvedTheme;
  htmlProps: {
    'data-theme': ThemeId;
    'data-org-theme'?: '';
    style?: CSSProperties;
  };
  orgQuery: { orgId: number | null; loader: LoaderOrgTheme | undefined };
} {
  // Not window.location: on Back it names the next page while this one is still shown.
  const { pathname } = useLocation();
  const matches = useMatches();
  const page = useMemo(() => pageRefFor(pathname), [pathname]);
  const entity = loaderEntity(page.kind, matches);
  const loader = useMemo(() => loaderOrgTheme(entity), [entity]);

  const subscribe = useCallback(
    (onChange: () => void) => {
      const unsubscribes = [
        subscribeThemeInputs(onChange),
        subscribePageOrgSources(client, onChange),
      ];
      return () => unsubscribes.forEach((unsubscribe) => unsubscribe());
    },
    [client],
  );
  // A string compares by value, so an unchanged input never renders again.
  const snapshot = useSyncExternalStore(
    subscribe,
    () => JSON.stringify(browserInputs(page, entity, loader, client)),
    getServerSnapshot,
  );
  const inputs = useMemo(
    () =>
      snapshot ? (JSON.parse(snapshot) as ThemeInputs) : serverInputs(loader),
    [snapshot, loader],
  );

  const { orgTheme, orgId, queryOrgId, waiting } = inputs;
  useLayoutEffect(() => recordOrgTheme(orgTheme), [orgTheme]);
  useLayoutEffect(
    () => trackHold(page.key, orgId, waiting),
    [page.key, orgId, waiting],
  );
  useLayoutEffect(() => () => setThemePreview(undefined), [pathname]);

  return useMemo(() => {
    const resolved = resolveTheme({ ...inputs, preview: inputs.preview });
    return {
      resolved,
      htmlProps: {
        'data-theme': resolved.id,
        ...(resolved.source === 'org' && { 'data-org-theme': '' as const }),
        ...(Object.keys(resolved.vars).length > 0 && {
          style: resolved.vars as CSSProperties,
        }),
      },
      orgQuery: { orgId: queryOrgId, loader },
    };
  }, [inputs, queryOrgId, loader]);
}
