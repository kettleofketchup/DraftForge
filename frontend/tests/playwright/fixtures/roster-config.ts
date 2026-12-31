/**
 * Roster configuration E2E fixtures (backend tests.data.roster_config).
 *
 * Roster Config Org (pk 103): owner 9720, one series and one upcoming event.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface RosterConfigData {
  org_pk: number;
  owner_pk: number;
  event_pk: number;
  series_pk: number;
}

/** Rebuild the org's series, event and event defaults; returns their pks. */
export async function resetRosterConfigData(
  context: BrowserContext,
): Promise<RosterConfigData> {
  const resp = await context.request.post(
    `${API_URL}/tests/roster-config/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `roster-config reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<RosterConfigData>;
}
