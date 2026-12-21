/**
 * Event eligibility UI E2E fixtures (backend tests.data.eligibility_ui).
 *
 * Eligibility UI Org (pk 95), host 9900 and one player and event per
 * scenario, so tests never share a signup row, and one series.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface EligibilityScenario {
  event_pk: number;
  user_pk: number;
}

export interface EligibilityUiData {
  org_pk: number;
  host_pk: number;
  guild_id: string;
  channel_id: string;
  channel_label: string;
  series_pk: number;
  scenarios: Record<'refused' | 'friend_id' | 'pending', EligibilityScenario>;
}

/** Rebuild only this feature's users, events and org defaults. */
export async function resetEligibilityUiData(
  context: BrowserContext,
): Promise<EligibilityUiData> {
  const resp = await context.request.post(
    `${API_URL}/tests/eligibility-ui/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `eligibility-ui reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<EligibilityUiData>;
}
