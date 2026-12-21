/**
 * Sign-up window E2E fixtures (backend tests.data.signup_windows).
 *
 * Signup Windows Org (pk 94): a host, a contributor, a member and a late
 * member; one event whose rank windows are open for staff and contributors
 * only, and one in roll call that takes sign-ups until it ends.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface SignupWindowsData {
  org_pk: number;
  host_pk: number;
  contributor_pk: number;
  member_pk: number;
  late_pk: number;
  early_event_pk: number;
  late_event_pk: number;
}

/** Rebuild only this feature's users and events; returns the new pks. */
export async function resetSignupWindowsData(
  context: BrowserContext,
): Promise<SignupWindowsData> {
  const resp = await context.request.post(
    `${API_URL}/tests/signup-windows/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `signup-windows reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<SignupWindowsData>;
}
