/**
 * Staff placement override E2E fixtures (backend tests.data.staff_placement).
 *
 * Staff Placement Org (pk 97): host 9670, eligible member 9671, and 9672 who
 * is not a member and has no Steam ID. One members-only event that requires
 * a Steam ID.
 *
 * A second event, "Staff placement: gated rosters", has full rosters upper
 * (3000-3400) and lower (up to 3200) on reported Dota MMR, seated by
 * 9673-9676. 9677 awaits sort, 9678 is out of range and 9679 is a Maybe on
 * upper's fill list.
 */

import type { APIRequestContext } from '@playwright/test';
import { API_URL } from './base-url';

export type StaffOverridePolicy = 'silent' | 'confirm' | 'block';

export const STAFF_PLACEMENT_GATED_EVENT = 'Staff placement: gated rosters';
export const STAFF_PLACEMENT_UPPER_SEATED_PKS = [9673, 9674] as const;
export const STAFF_PLACEMENT_LOWER_SEATED_PKS = [9675, 9676] as const;
export const STAFF_PLACEMENT_AWAITING_SORT_PK = 9677;
export const STAFF_PLACEMENT_OUT_OF_RANGE_PK = 9678;
export const STAFF_PLACEMENT_FILL_MAYBE_PK = 9679;

export interface StaffPlacementData {
  org_pk: number;
  host_pk: number;
  event_pk: number;
  member_pk: number;
  member_username: string;
  outsider_pk: number;
  outsider_username: string;
  gated_event_pk: number;
  gated_event_name: string;
  upper_roster_key: string;
  lower_roster_key: string;
  upper_seated_pks: number[];
  lower_seated_pks: number[];
  awaiting_sort_pk: number;
  awaiting_sort_username: string;
  out_of_range_pk: number;
  out_of_range_username: string;
  fill_maybe_pk: number;
  fill_maybe_username: string;
}

export interface ResetStaffPlacementOptions {
  /** Org 97's staff override policy after the reset; defaults to silent. */
  policy?: StaffOverridePolicy;
}

/**
 * Rebuild only this feature's users and events and reset the org's override
 * policy (every warning code on); returns the new pks. Takes a page or a
 * browser context.
 */
export async function resetStaffPlacementData(
  target: { request: APIRequestContext },
  options: ResetStaffPlacementOptions = {},
): Promise<StaffPlacementData> {
  const resp = await target.request.post(
    `${API_URL}/tests/staff-placement/reset/`,
    { data: options.policy ? { policy: options.policy } : {} },
  );
  if (!resp.ok()) {
    throw new Error(
      `staff-placement reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<StaffPlacementData>;
}
