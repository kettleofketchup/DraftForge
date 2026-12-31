/**
 * Organization theme E2E fixtures (backend tests.data.org_theme).
 *
 * The themed (104) and plain (105) organizations are read-only: specs run in
 * parallel against them. Only the editor organization (106) may be changed.
 */

import type { APIResponse, BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface OrgThemeData {
  themed_org_pk: number;
  plain_org_pk: number;
  editor_org_pk: number;
  admin_pk: number;
  staff_pk: number;
  league_pk: number;
  event_pk: number;
  tournament_pk: number;
  event_only_tournament_pk: number;
  plain_tournament_pk: number;
  herodraft_pk: number;
}

async function parse(resp: APIResponse, what: string): Promise<OrgThemeData> {
  if (!resp.ok()) {
    throw new Error(
      `org-theme ${what} failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<OrgThemeData>;
}

export async function getOrgThemeData(
  context: BrowserContext,
): Promise<OrgThemeData> {
  return parse(
    await context.request.get(`${API_URL}/tests/org-theme/data/`),
    'data',
  );
}

/** Restores only the editor organization's theme. */
export async function resetEditorOrgTheme(
  context: BrowserContext,
): Promise<OrgThemeData> {
  return parse(
    await context.request.post(`${API_URL}/tests/org-theme/reset/`),
    'reset',
  );
}
