import type { QueryClient } from '@tanstack/react-query';

import { orgThemeKey, orgThemeQueryOptions } from '~/features/org-theme/api';

import { viewerThemeInputs } from './inputs';

export const WARM_MS = 300;

/** For `clientLoader`s: a short wait, so that a page and its theme appear together. Never rejects. */
export async function warmOrgTheme(
  client: QueryClient,
  orgId: number | null | undefined,
): Promise<void> {
  if (!orgId || !viewerThemeInputs().orgThemesAllowed) return;
  if (client.getQueryData(orgThemeKey(orgId)) !== undefined) return;
  let timer: ReturnType<typeof setTimeout> | undefined;
  await Promise.race([
    client.prefetchQuery(orgThemeQueryOptions(orgId)),
    new Promise<void>((resolve) => {
      timer = setTimeout(resolve, WARM_MS);
    }),
  ]);
  clearTimeout(timer);
}
