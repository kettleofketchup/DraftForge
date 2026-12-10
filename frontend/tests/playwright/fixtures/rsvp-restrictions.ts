/**
 * Member RSVP restriction E2E fixtures (backend tests.data.rsvp_restrictions).
 *
 * RSVP Restrictions Org (pk 93): owner 9700, restricted member 9701 and
 * unrestricted member 9702, plus one event limited to Maybe for restricted
 * members.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface RsvpRestrictionsData {
  org_pk: number;
  host_pk: number;
  restricted_pk: number;
  member_pk: number;
  event_pk: number;
}

/** Rebuild only this feature's users, restrictions and event. */
export async function resetRsvpRestrictionsData(
  context: BrowserContext,
): Promise<RsvpRestrictionsData> {
  const resp = await context.request.post(
    `${API_URL}/tests/rsvp-restrictions/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `rsvp-restrictions reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<RsvpRestrictionsData>;
}
