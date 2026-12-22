/**
 * Members-only signup E2E fixtures (backend tests.data.members_only_signups).
 *
 * Members Only Org (pk 96): host 9660, non-member 9661 and one event open to
 * anyone until the spec edits it.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface MembersOnlySignupsData {
  org_pk: number;
  org_name: string;
  host_pk: number;
  event_pk: number;
  user_pk: number;
}

/** Rebuild only this feature's users and event; returns the new pks. */
export async function resetMembersOnlySignupsData(
  context: BrowserContext,
): Promise<MembersOnlySignupsData> {
  const resp = await context.request.post(
    `${API_URL}/tests/members-only-signups/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `members-only-signups reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<MembersOnlySignupsData>;
}
