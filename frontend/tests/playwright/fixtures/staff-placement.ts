/**
 * Staff placement override E2E fixtures (backend tests.data.staff_placement).
 *
 * Staff Placement Org (pk 97): host 9670, eligible member 9671, and 9672 who
 * is not a member and has no Steam ID. One members-only event that requires
 * a Steam ID.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface StaffPlacementData {
  org_pk: number;
  host_pk: number;
  event_pk: number;
  member_pk: number;
  member_username: string;
  outsider_pk: number;
  outsider_username: string;
}

/** Rebuild only this feature's users and event; returns the new pks. */
export async function resetStaffPlacementData(
  context: BrowserContext,
): Promise<StaffPlacementData> {
  const resp = await context.request.post(
    `${API_URL}/tests/staff-placement/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `staff-placement reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<StaffPlacementData>;
}
