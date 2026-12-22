/**
 * Steam ID and proof E2E fixtures (backend tests.data.proof_requirements).
 *
 * Proof Requirements Org (pk 98): owner 9960, a held member with an
 * unvalidated rank screenshot (9961), a member without a Steam ID (9962) and
 * a plain member (9963).
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface ProofRequirementsData {
  org_pk: number;
  host_pk: number;
  held_pk: number;
  no_steam_pk: number;
  viewer_pk: number;
  proof_event_pk: number;
  steam_event_pk: number;
  held_signup_pk: number;
}

/** Rebuild only this feature's users, profiles and events. */
export async function resetProofRequirementsData(
  context: BrowserContext,
): Promise<ProofRequirementsData> {
  const resp = await context.request.post(
    `${API_URL}/tests/proof-requirements/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `proof-requirements reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<ProofRequirementsData>;
}
