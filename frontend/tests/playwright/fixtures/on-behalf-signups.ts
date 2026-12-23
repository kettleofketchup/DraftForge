/**
 * On-behalf signup E2E fixtures (backend tests.data.on_behalf_signups).
 *
 * On Behalf Org (pk 99): host 9680, actor 9681, ready member 9682 and
 * incomplete member 9683, plus one event that allows on-behalf signups.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface OnBehalfSignupsData {
  org_pk: number;
  event_pk: number;
  host_pk: number;
  actor_pk: number;
  ready_pk: number;
  ready_name: string;
  incomplete_pk: number;
  incomplete_name: string;
}

/** Rebuild only this feature's users and event; returns the new pks. */
export async function resetOnBehalfSignupsData(
  context: BrowserContext,
): Promise<OnBehalfSignupsData> {
  const resp = await context.request.post(
    `${API_URL}/tests/on-behalf-signups/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `on-behalf-signups reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<OnBehalfSignupsData>;
}
