import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';

import { orgThemeKey, orgThemeQueryOptions } from '~/features/org-theme/api';
import { getLogger } from '~/lib/logger';

import type { LoaderOrgTheme } from './pageOrgTheme';

const log = getLogger('ThemeController');

interface OrgThemeSource {
  orgId: number;
  loader: LoaderOrgTheme | undefined;
}

function OrgThemeQuery({ orgId, loader }: OrgThemeSource) {
  const client = useQueryClient();
  // Runs before useQuery's effect, which then sees an old entry and requests a new one.
  useEffect(() => {
    if (!loader?.usable || loader.orgPk !== orgId) return;
    const key = orgThemeKey(orgId);
    if (client.getQueryData(key) === undefined)
      client.setQueryData(key, loader.theme, { updatedAt: 0 });
  }, [client, loader, orgId]);

  const { error } = useQuery(orgThemeQueryOptions(orgId));
  useEffect(() => {
    if (error)
      log.warn('org_theme_load_failed', { org_id: orgId, error: error.name });
  }, [error, orgId]);
  return null;
}

/** Keeps the page's organization theme in the query cache, where `useAppliedTheme` reads it. */
export function ThemeController({
  orgId,
  loader,
}: {
  /** `null` on the server too: its query client is shared by all requests. */
  orgId: number | null;
  loader: LoaderOrgTheme | undefined;
}) {
  if (orgId === null) return null;
  return <OrgThemeQuery key={orgId} orgId={orgId} loader={loader} />;
}
