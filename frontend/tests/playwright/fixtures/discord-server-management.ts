import type { APIRequestContext, BrowserContext, Page } from '@playwright/test';
import { expect } from '@playwright/test';
import { API_URL } from './base-url';
import { postWithCsrf } from './events';

export interface DsmWrite {
  method: string;
  path: string;
  json: Record<string, unknown> | null;
}
export interface DsmData {
  org_pk: number;
  league_pk: number;
  tournament_pk: number;
  event_pk: number;
  category_id: string;
  voice_ids: string[];
  users: Record<
    'owner' | 'admin' | 'staff' | 'member' | 'league_staff' | 'site_admin',
    number
  >;
  fake_writes: DsmWrite[];
}
export type DsmScenario =
  | 'all_granted'
  | 'missing_manage_roles'
  | 'role_above_bot'
  | 'adoptable_role_with_permissions'
  | 'private_child'
  | 'no_lobby';
const base = `${API_URL}/tests/discord-server-management`;

export async function resetDsm(
  request: APIRequestContext,
  enabled = true,
): Promise<DsmData> {
  const response = await request.post(`${base}/reset/`, { data: { enabled } });
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

export async function dsmData(context: BrowserContext): Promise<DsmData> {
  const response = await context.request.get(`${base}/data/`);
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

export async function dsmScenario(
  context: BrowserContext,
  scenario: DsmScenario,
): Promise<void> {
  const response = await postWithCsrf(context, `${base}/scenario/`, {
    scenario,
  });
  expect(response.ok(), await response.text()).toBe(true);
}

export async function runDsmPending(
  context: BrowserContext,
  body: { org_sync: true } | { job_id: string },
) {
  const response = await postWithCsrf(context, `${base}/run-pending/`, body);
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

export async function mockDsmBotStatus(
  page: Page,
  orgPk: number,
): Promise<void> {
  await page.route(
    `**/api/discord/organizations/${orgPk}/bot-status/`,
    (route) =>
      route.fulfill({
        json: { has_bot: true, reason: null, guild_name: 'Tournament Server' },
      }),
  );
}

export async function dsmJobClick(
  page: Page,
  context: BrowserContext,
  testId: string,
  url: string,
  method = 'POST',
) {
  const accepted = page.waitForResponse(
    (r) => r.url().endsWith(url) && r.request().method() === method,
  );
  await page.getByTestId(testId).click();
  const response = await accepted;
  expect(response.status(), await response.text()).toBe(202);
  const { job_id } = await response.json();
  return runDsmPending(context, { job_id });
}
