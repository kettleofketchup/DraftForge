import { queryOptions } from '@tanstack/react-query';
import { z } from 'zod';

import api from '~/components/api/axios';
import { parseOrgTheme } from '~/theme/orgTheme';

import {
  OrgThemeConfigSchema,
  OrgThemeResponseSchema,
  type OrgThemeConfig,
  type OrgThemeUpdate,
} from './api.generated';

const STALE_MS = 5 * 60 * 1000;

const url = (orgId: number) => `/organizations/${orgId}/theme/`;

// `parseOrgTheme` checks the theme itself: one this build does not know must not fail the request.
const PublicResponseSchema = OrgThemeResponseSchema.extend({
  theme: z.unknown(),
});
const SavedResponseSchema = OrgThemeResponseSchema.extend({
  theme: OrgThemeConfigSchema,
});

export const orgThemeKey = (orgId: number) => ['org-theme', orgId] as const;

async function getOrgTheme(orgId: number): Promise<OrgThemeConfig | null> {
  const response = await api.get(url(orgId), {
    skipActivityErrorHandling: true,
  });
  return parseOrgTheme(PublicResponseSchema.parse(response.data).theme);
}

export function orgThemeQueryOptions(orgId: number) {
  return queryOptions({
    queryKey: orgThemeKey(orgId),
    queryFn: () => getOrgTheme(orgId),
    staleTime: STALE_MS,
  });
}

export async function saveOrgTheme(
  orgId: number,
  theme: OrgThemeUpdate,
): Promise<OrgThemeConfig> {
  const response = await api.put(url(orgId), theme);
  return SavedResponseSchema.parse(response.data).theme;
}

export async function resetOrgTheme(orgId: number): Promise<null> {
  await api.delete(url(orgId));
  return null;
}
