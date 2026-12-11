/**
 * Organization promotion credit: an admin chooses organization contact
 * credit on a guild-only binding, imported invitations and follow-ups earn
 * eventless points once, and history locks the mode. Uses the isolated
 * "Org Promotion Credit" scope (tests.populate.org_promotion_credit); no
 * outbound transport is configured.
 */
import type { BrowserContext, Page } from '@playwright/test';
import {
  connectionApi,
  expect,
  leaderboardByUser,
  loginPromotionCredit,
  promotionCreditFixture,
  putPromotionBinding,
  test,
  visitAndWaitForHydration,
  type OrgPromotionCreditData,
  type OrgPromotionCreditState,
} from '../fixtures';
import { API_URL } from '../fixtures/base-url';

type CreditMode = 'event' | 'organization';
type Reason = 'EVENT_INVITE' | 'FOLLOW_UP' | 'GENERAL';
type ContactEntry = Record<string, string | boolean | null>;
interface ImportCounts {
  applied: number;
  unchanged: number;
  credited: number;
  retracted: number;
}

const OCTOBER = {
  recorded_at: '2026-10-12T16:00:00Z',
  contact_date_ny: '2026-10-12',
};
const NOVEMBER = {
  recorded_at: '2026-11-12T16:00:00Z',
  contact_date_ny: '2026-11-12',
};
const OCCASION_ID = '88';

interface Range {
  after: string;
  through: string;
}

/** The whole source log from its start through the newest posted contact. */
function fullRange(entries: ContactEntry[]): Range {
  const ids = entries.map((e) => Number(e.source_contact_id));
  return { after: '0', through: String(Math.max(...ids)) };
}

let data: OrgPromotionCreditData;

async function openPromotionBinding(page: Page): Promise<void> {
  await visitAndWaitForHydration(
    page,
    `/organizations/${data.org.pk}?settings=api-access`,
  );
  await expect(page.getByTestId('org-settings-api-access')).toBeVisible();
  await page
    .getByTestId(`api-connection-manage-${data.connection_id}`)
    .first()
    .click();
  await expect(page.getByTestId('api-connection-dialog')).toBeVisible();
  await page.getByTestId('api-connection-tab-promotion').click();
  await expect(
    page.getByTestId('api-connection-promotion-binding'),
  ).toBeVisible();
}

async function saveBinding(page: Page, mode: CreditMode): Promise<void> {
  await page.getByTestId(`api-connection-credit-${mode}`).click();
  const saved = page.waitForResponse(
    (r) =>
      r.request().method() === 'PUT' &&
      r.url().endsWith(`/${data.connection_id}/promotion-binding/`),
  );
  await page.getByTestId('api-connection-binding-save').click();
  const response = await saved;
  expect(response.status()).toBe(200);
  expect(await response.json()).toMatchObject({
    credit_mode: mode,
    transport: 'held',
    adopted: true,
  });
}

async function issueKey(context: BrowserContext): Promise<string> {
  const issued = await connectionApi<{ credential: { token: string } }>(
    context,
    data.org.pk,
    'POST',
    `${data.connection_id}/issue-key/`,
    { confirmed_operations: ['promotion:import'] },
  );
  return issued.credential.token;
}

function contact(
  id: number,
  reason: Reason = 'EVENT_INVITE',
  extra: ContactEntry = {},
): ContactEntry {
  return {
    source_contact_id: String(id),
    target_discord_id: data.users.target.discord_id,
    promoter_discord_id: data.users.promoter.discord_id,
    ...OCTOBER,
    contact_method: 'DISCORD_DM',
    contact_reason: reason,
    occasion_id: null,
    event_date: null,
    forced: false,
    ...extra,
  };
}

async function postContacts(
  context: BrowserContext,
  token: string,
  entries: ContactEntry[],
  range: Range = fullRange(entries),
) {
  return context.request.post(
    `${API_URL}/organizations/${data.org.pk}/integration/v1/contact-receipts/`,
    {
      headers: { Authorization: `Bearer ${token}` },
      data: {
        source: 'contact_log',
        guild_id: data.guild_id,
        scan_started_at: new Date().toISOString(),
        range,
        skipped_ids: [],
        entries,
      },
    },
  );
}

async function importContacts(
  context: BrowserContext,
  token: string,
  entries: ContactEntry[],
  range: Range = fullRange(entries),
): Promise<ImportCounts> {
  const response = await postContacts(context, token, entries, range);
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()) as ImportCounts;
}

function ledger(context: BrowserContext): Promise<OrgPromotionCreditState> {
  return promotionCreditFixture(context.request, 'state');
}

async function openPromoterBreakdown(
  page: Page,
  context: BrowserContext,
  points: number,
): Promise<void> {
  const row = (await leaderboardByUser(context, data.org.pk)).get(
    data.users.promoter.pk,
  );
  expect(row?.points).toBe(points);
  await visitAndWaitForHydration(
    page,
    `/organizations/${data.org.pk}?tab=contributions`,
  );
  await page.getByTestId(`contributions-row-${row!.org_user_pk}`).click();
  await expect(page.getByTestId('contributions-breakdown')).toBeVisible();
}

function breakdownEntries(page: Page) {
  return page
    .getByTestId('contributions-breakdown')
    .locator('[data-testid^="contributions-entry-"]');
}

test.describe('Organization promotion credit @cicd', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeEach(async ({ request }) => {
    data = await promotionCreditFixture(request, 'reset');
  });

  test('admin saves guild-only organization mode and sees promoter credit', async ({
    page,
    context,
  }) => {
    await loginPromotionCredit(context, 'admin');
    await openPromotionBinding(page);
    const settingsUrl = page.url();
    const documentGets: string[] = [];
    page.on('request', (r) => {
      if (r.isNavigationRequest() && r.method() === 'GET')
        documentGets.push(r.url());
    });
    await expect(
      page.getByTestId('api-connection-binding-event-0'),
    ).toHaveCount(0);
    await saveBinding(page, 'organization');
    expect(documentGets).toEqual([]);
    expect(page.url()).toBe(settingsUrl);
    await expect(page.getByTestId('api-connection-dialog')).toBeVisible();

    const config = await connectionApi<Record<string, unknown>>(
      context,
      data.org.pk,
      'GET',
      `${data.connection_id}/`,
    );
    expect(config).toMatchObject({
      inbound_enabled: true,
      operations: ['promotion:import'],
      promotion_push_enabled: false,
    });

    const result = await importContacts(context, await issueKey(context), [
      contact(1),
      contact(2, 'FOLLOW_UP'),
      contact(3, 'GENERAL'),
    ]);
    expect(result).toMatchObject({ applied: 3, credited: 2 });
    const state = await ledger(context);
    expect(state.total).toBe(14);
    expect(state.entries).toHaveLength(2);
    expect(state.entries.every((e) => e.event_id === null)).toBe(true);
    expect(state.receipts.map((r) => [r.point_status, r.event_id])).toEqual([
      ['credited', null],
      ['credited', null],
      ['not_applicable', null],
    ]);

    await openPromoterBreakdown(page, context, 14);
    await expect(breakdownEntries(page)).toHaveCount(2);
  });

  test('replay edit and retract reconcile once', async ({ page, context }) => {
    await loginPromotionCredit(context, 'admin');
    await openPromotionBinding(page);
    await saveBinding(page, 'organization');
    const token = await issueKey(context);
    const original = [contact(1), contact(2, 'FOLLOW_UP')];
    await importContacts(context, token, original);
    const imported = await ledger(context);
    expect(imported.months).toEqual({ '2026-10': 14 });

    expect((await importContacts(context, token, original)).unchanged).toBe(2);
    expect(await ledger(context)).toEqual(imported);

    const revised = [contact(1, 'EVENT_INVITE', NOVEMBER), original[1]];
    await importContacts(context, token, revised);
    const edited = await ledger(context);
    expect(edited.entries).toHaveLength(4);
    expect(edited.total).toBe(14);
    expect(edited.months).toEqual({ '2026-10': 7, '2026-11': 7 });
    const reversal = edited.entries.find((e) => e.points < 0);
    expect(reversal?.points).toBe(-7);
    const reversed = imported.entries.find(
      (e) => e.id === reversal?.reversal_of_id,
    );
    expect(reversed?.occurred_at).toContain('2026-10-12');

    expect((await importContacts(context, token, revised)).unchanged).toBe(2);
    expect(await ledger(context)).toEqual(edited);

    // Retraction ignores receipts imported within the grace window.
    await promotionCreditFixture(context.request, 'age');
    const range = { after: '0', through: '2' };
    expect(
      (await importContacts(context, token, [revised[1]], range)).retracted,
    ).toBe(1);
    const retracted = await ledger(context);
    expect(retracted.entries).toHaveLength(5);
    expect(retracted.total).toBe(7);
    expect(retracted.months).toEqual({ '2026-10': 7, '2026-11': 0 });
    expect(retracted.receipts[0].point_status).toBe('retracted');

    await importContacts(context, token, [revised[1]], range);
    expect(await ledger(context)).toEqual(retracted);

    await openPromoterBreakdown(page, context, 7);
    await expect(breakdownEntries(page)).toHaveCount(5);
  });

  test('history locks mode and explains operator action', async ({
    page,
    context,
  }) => {
    await loginPromotionCredit(context, 'admin');
    await openPromotionBinding(page);
    await saveBinding(page, 'organization');
    await importContacts(context, await issueKey(context), [contact(1)]);

    await openPromotionBinding(page);
    await expect(
      page.getByTestId('api-connection-credit-organization'),
    ).toBeChecked();
    await expect(
      page.getByTestId('api-connection-credit-event'),
    ).toBeDisabled();
    await expect(
      page.getByTestId('api-connection-credit-organization'),
    ).toBeDisabled();
    await expect(
      page.getByTestId('api-connection-promotion-binding'),
    ).toContainText('operator');

    const before = await ledger(context);
    const response = await putPromotionBinding(context, data, {
      events: [],
      credit_mode: 'event',
    });
    expect(response.status()).toBe(409);
    expect(await response.json()).toMatchObject({ code: 'credit_mode_locked' });
    expect(await ledger(context)).toEqual(before);
  });

  test('non-admin cannot edit', async ({ page, context }) => {
    for (const role of ['promoter', 'target', 'outsider'] as const) {
      await context.clearCookies();
      await loginPromotionCredit(context, role);
      await visitAndWaitForHydration(
        page,
        `/organizations/${data.org.pk}?settings=api-access`,
      );
      await expect(
        page.getByTestId('api-connection-promotion-binding'),
      ).toHaveCount(0);
      const response = await putPromotionBinding(context, data, {
        events: [],
        credit_mode: 'organization',
      });
      expect(response.status(), role).toBe(403);
    }
    const state = await ledger(context);
    expect(state.entries).toEqual([]);
    expect(state.receipts).toEqual([]);
  });

  test('legacy event mode remains unchanged', async ({ page, context }) => {
    await loginPromotionCredit(context, 'admin');
    await openPromotionBinding(page);
    await expect(page.getByTestId('api-connection-credit-event')).toBeChecked();
    await page.getByTestId('api-connection-binding-add').click();
    await page
      .getByTestId('api-connection-binding-event-0')
      .fill(String(data.event_id));
    await page
      .getByTestId('api-connection-binding-occasion-0')
      .fill(OCCASION_ID);
    await saveBinding(page, 'event');
    const token = await issueKey(context);
    const mapped = { occasion_id: OCCASION_ID };
    const entries = [
      contact(1, 'EVENT_INVITE', mapped),
      contact(2, 'EVENT_INVITE', mapped),
      contact(3, 'FOLLOW_UP', mapped),
      contact(4, 'GENERAL', mapped),
    ];
    expect((await importContacts(context, token, entries)).credited).toBe(1);
    const state = await ledger(context);
    expect(state.total).toBe(7);
    expect(state.entries).toHaveLength(1);
    expect(state.entries[0].event_id).toBe(data.event_id);
    expect(state.receipts.map((r) => r.point_status)).toEqual([
      'credited',
      'duplicate',
      'not_applicable',
      'not_applicable',
    ]);

    await importContacts(context, token, entries);
    expect(await ledger(context)).toEqual(state);

    const eventless = await postContacts(context, token, [contact(5)], {
      after: '4',
      through: '5',
    });
    expect(eventless.status()).toBe(200);
    const afterEventless = await ledger(context);
    expect(afterEventless.total).toBe(state.total);
    expect(afterEventless.entries).toEqual(state.entries);
    expect(afterEventless.receipts).toHaveLength(5);
    expect(afterEventless.receipts[4]).toMatchObject({
      point_status: 'not_applicable',
      event_id: null,
    });

    await openPromoterBreakdown(page, context, 7);
    await expect(breakdownEntries(page)).toHaveCount(1);
  });
});
