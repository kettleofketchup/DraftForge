import type { APIRequestContext, APIResponse } from '@playwright/test';

import { API_URL } from './base-url';

export interface OrgNavigationData {
  org: { pk: number; name: string };
  users: Record<
    'admin' | 'member' | 'outsider',
    { pk: number; username: string }
  >;
  counts: {
    leagues: number;
    events: number;
    users: number;
    claims_pending: number;
    mmr_pending: number;
  };
  tracks: { value: string; label: string }[];
}

async function readData(response: APIResponse): Promise<OrgNavigationData> {
  if (!response.ok()) {
    throw new Error(
      `Organization navigation fixture: ${response.status()} ${await response.text()}`,
    );
  }
  return response.json() as Promise<OrgNavigationData>;
}

export async function getOrgNavigationData(
  request: APIRequestContext,
): Promise<OrgNavigationData> {
  return readData(await request.get(`${API_URL}/tests/org-navigation/data/`));
}

export async function resetOrgNavigation(
  request: APIRequestContext,
): Promise<OrgNavigationData> {
  return readData(await request.post(`${API_URL}/tests/org-navigation/reset/`));
}
