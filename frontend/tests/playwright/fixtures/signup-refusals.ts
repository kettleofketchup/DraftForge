/**
 * Actionable signup refusal E2E fixtures (backend tests.data.signup_refusals).
 *
 * Signup Refusals Org (pk 91), host 9600 and one player and event per
 * admission scenario, so tests never share a signup row. The members-only
 * player (9606) is not an org member.
 */

import type { BrowserContext } from '@playwright/test';
import { API_URL } from './base-url';

export interface RefusalScenario {
  event_pk: number;
  user_pk: number;
}

export interface SignupRefusalsData {
  org_pk: number;
  host_pk: number;
  channel_id: string;
  guild_id: string;
  channel_label: string;
  scenarios: Record<
    'multi' | 'fixable' | 'pending' | 'manual' | 'modal' | 'members_only',
    RefusalScenario
  >;
}

/** Rebuild only this feature's users and events; returns the new pks. */
export async function resetSignupRefusalsData(
  context: BrowserContext,
): Promise<SignupRefusalsData> {
  const resp = await context.request.post(
    `${API_URL}/tests/signup-refusals/reset/`,
  );
  if (!resp.ok()) {
    throw new Error(
      `signup-refusals reset failed: ${resp.status()} ${await resp.text()}`,
    );
  }
  return resp.json() as Promise<SignupRefusalsData>;
}

/** The player's signup rows for an event, read through the public API. */
export async function signupsFor(
  context: BrowserContext,
  eventPk: number,
  userPk: number,
): Promise<{ status: string }[]> {
  const resp = await context.request.get(
    `${API_URL}/events/signups/?event=${eventPk}`,
  );
  if (!resp.ok()) {
    throw new Error(`signups read failed: ${resp.status()}`);
  }
  const body = (await resp.json()) as
    | { user: number; status: string }[]
    | { results: { user: number; status: string }[] };
  const rows = Array.isArray(body) ? body : body.results;
  return rows.filter((row) => row.user === userPk);
}
