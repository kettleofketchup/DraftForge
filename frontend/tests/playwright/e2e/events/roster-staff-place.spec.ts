/**
 * Staff placement onto gated rosters (#524, RS-23, RS-38): the Waitlist tab's
 * Sort action places a held member on a roster, optionally over capacity;
 * override warnings follow the org's staff override policy, and approving a
 * Maybe onto a freed main seat names the Maybe rule.
 *
 * Uses the isolated "Staff placement: gated rosters" event (backend
 * tests.data.staff_placement), reset before each test.
 */

import type { BrowserContext, Page } from '@playwright/test';
import { expect, test, visitAndWaitForHydration } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import { patchWithCsrf, postWithCsrf } from '../../fixtures/events';
import {
  resetStaffPlacementData,
  type StaffOverridePolicy,
  type StaffPlacementData,
} from '../../fixtures/staff-placement';

test.describe.configure({ mode: 'default' });

interface SignupRow {
  id: number;
  user: number;
  status: string;
  placement: string;
  roster: number | null;
  forced?: boolean;
}

let data: StaffPlacementData;

async function reset(
  browser: import('@playwright/test').Browser,
  policy: StaffOverridePolicy,
): Promise<void> {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  data = await resetStaffPlacementData(context, { policy });
  await context.close();
}

async function rows(context: BrowserContext): Promise<Map<number, SignupRow>> {
  const resp = await context.request.get(
    `${API_URL}/events/signups/?event=${data.gated_event_pk}`,
  );
  expect(resp.ok(), `signups read ${resp.status()}`).toBeTruthy();
  const body = (await resp.json()) as SignupRow[] | { results: SignupRow[] };
  const list = Array.isArray(body) ? body : body.results;
  return new Map(list.map((row) => [row.user, row]));
}

async function rowOf(
  context: BrowserContext,
  userPk: number,
): Promise<SignupRow> {
  const row = (await rows(context)).get(userPk);
  expect(row, `signup for ${userPk}`).toBeDefined();
  return row!;
}

async function openWaitlist(page: Page): Promise<void> {
  await visitAndWaitForHydration(page, `/events/${data.gated_event_pk}`);
  await page.getByTestId('event-tab-waitlist').click();
}

async function openSort(
  page: Page,
  signupId: number,
  rosterKey: string,
): Promise<ReturnType<Page['getByTestId']>> {
  await openWaitlist(page);
  const panel = page.locator('[role="tabpanel"][data-state="active"]');
  await panel.getByTestId(`sort-signup-${signupId}`).click();
  const dialog = page.getByTestId('sort-signup-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByTestId(`sort-roster-open-${rosterKey}`)).toHaveText(
    'Full (2 of 2)',
  );
  await dialog.getByTestId(`sort-roster-option-${rosterKey}`).click();
  return dialog;
}

async function violationCodes(page: Page): Promise<string[]> {
  return page
    .getByTestId('override-warning-dialog')
    .locator('[data-testid^="override-violation-"]')
    .evaluateAll((els) =>
      els.map((el) =>
        (el.getAttribute('data-testid') ?? '')
          .replace(/^override-violation-/, '')
          .replace(/-\d+$/, ''),
      ),
    );
}

async function seatedUnchanged(context: BrowserContext): Promise<void> {
  const byUser = await rows(context);
  const upper = byUser.get(data.upper_seated_pks[0])!.roster;
  const lower = byUser.get(data.lower_seated_pks[0])!.roster;
  for (const [pks, roster] of [
    [data.upper_seated_pks, upper],
    [data.lower_seated_pks, lower],
  ] as const) {
    for (const pk of pks) {
      const row = byUser.get(pk)!;
      expect([row.status, row.placement, row.roster], `seated ${pk}`).toEqual([
        'approved',
        'main',
        roster,
      ]);
    }
  }
}

test.describe('Roster staff placement (@cicd)', () => {
  test('confirm: forcing an awaiting-sort member lists only over capacity', async ({
    browser,
    page,
    context,
  }) => {
    await reset(browser, 'confirm');
    await loginAsUser(context, data.host_pk);
    const target = await rowOf(context, data.awaiting_sort_pk);
    const upper = (await rowOf(context, data.upper_seated_pks[0])).roster;
    expect([target.status, target.placement]).toEqual([
      'waitlisted',
      'awaiting_sort',
    ]);

    const sort = await openSort(page, target.id, data.upper_roster_key);
    await sort.getByTestId('sort-force-main').click();
    await sort.getByTestId('sort-confirm').click();

    const dialog = page.getByTestId('override-warning-dialog');
    await expect(dialog).toBeVisible();
    expect(await violationCodes(page)).toEqual(['over_capacity']);
    await expect(
      dialog.getByTestId('override-violation-over_capacity-0'),
    ).toContainText('Upper is full (2 of 2)');
    await dialog.getByTestId('override-reason').fill('Finals stand-in');
    await dialog.getByTestId('override-confirm').click();
    await expect(dialog).not.toBeVisible();
    await expect(sort).not.toBeVisible();
    await expect(page.getByText(/seated on Upper$/).first()).toBeVisible();

    const placed = await rowOf(context, data.awaiting_sort_pk);
    expect([
      placed.status,
      placed.placement,
      placed.roster,
      placed.forced,
    ]).toEqual(['approved', 'main', upper, true]);
    await seatedUnchanged(context);

    await page.getByTestId('event-tab-history').click();
    const row = page
      .getByTestId(/^signup-history-row-\d+$/)
      .filter({ hasText: 'Finals stand-in' });
    await expect(row.getByTestId('signup-history-reason')).toContainText(
      'Finals stand-in',
    );
    await expect(row.getByTestId('signup-history-rules-chip')).toHaveText(
      'Overrode 1 rule',
    );
  });

  test('confirm: sorting an out-of-range member names the gate rule (AC1)', async ({
    browser,
    page,
    context,
  }) => {
    await reset(browser, 'confirm');
    await loginAsUser(context, data.host_pk);
    const target = await rowOf(context, data.out_of_range_pk);
    const upper = (await rowOf(context, data.upper_seated_pks[0])).roster;
    expect([target.status, target.placement]).toEqual([
      'waitlisted',
      'out_of_range',
    ]);

    const sort = await openSort(page, target.id, data.upper_roster_key);
    await sort.getByTestId('sort-force-main').click();
    await sort.getByTestId('sort-confirm').click();

    const dialog = page.getByTestId('override-warning-dialog');
    await expect(dialog).toBeVisible();
    expect(await violationCodes(page)).toEqual([
      'gate_out_of_range',
      'over_capacity',
    ]);
    await expect(
      dialog.getByTestId('override-violation-gate_out_of_range-0'),
    ).toContainText(
      "Reported Dota MMR 4,000 is outside every band of Upper's 3,000–3,400 gate",
    );
    await dialog.evaluate((el) =>
      Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished)),
    );
    await dialog.screenshot({
      path: 'test-results/roster-staff-place-gate-dialog.png',
    });
    await dialog.getByTestId('override-reason').fill('Captain asked for them');
    await dialog.getByTestId('override-confirm').click();
    await expect(dialog).not.toBeVisible();

    const placed = await rowOf(context, data.out_of_range_pk);
    expect([placed.status, placed.placement, placed.roster]).toEqual([
      'approved',
      'main',
      upper,
    ]);
  });

  test('silent: sorting onto a full roster without force joins its Waitlist', async ({
    browser,
    page,
    context,
  }) => {
    await reset(browser, 'silent');
    await loginAsUser(context, data.host_pk);
    const target = await rowOf(context, data.awaiting_sort_pk);
    const lower = (await rowOf(context, data.lower_seated_pks[0])).roster;

    const sort = await openSort(page, target.id, data.lower_roster_key);
    await expect(sort).toContainText(
      "Lower is full. Without this, Awaiting Sort joins Lower's Waitlist in sign-up order.",
    );
    await sort.getByTestId('sort-confirm').click();

    await expect(sort).not.toBeVisible();
    await expect(page.getByTestId('override-warning-dialog')).toHaveCount(0);
    await expect(
      page.getByText(/added to Lower's Waitlist$/).first(),
    ).toBeVisible();

    const placed = await rowOf(context, data.awaiting_sort_pk);
    expect([placed.status, placed.placement, placed.roster]).toEqual([
      'waitlisted',
      'fill',
      lower,
    ]);
    await seatedUnchanged(context);
  });

  test('block: the override is refused and nothing changes', async ({
    browser,
    page,
    context,
  }) => {
    await reset(browser, 'block');
    await loginAsUser(context, data.host_pk);
    const target = await rowOf(context, data.awaiting_sort_pk);

    const sort = await openSort(page, target.id, data.upper_roster_key);
    await sort.getByTestId('sort-force-main').click();
    await sort.getByTestId('sort-confirm').click();

    const dialog = page.getByTestId('override-warning-dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog.getByTestId('override-blocked-policy')).toBeVisible();
    await expect(dialog.getByTestId('override-confirm')).toHaveCount(0);
    expect(await violationCodes(page)).toEqual(['over_capacity']);
    await page.keyboard.press('Escape');
    await expect(dialog).not.toBeVisible();

    const after = await rowOf(context, data.awaiting_sort_pk);
    expect([after.status, after.placement]).toEqual([
      'waitlisted',
      'awaiting_sort',
    ]);
    await seatedUnchanged(context);
  });

  test('confirm: approving the Maybe onto a freed seat names the Maybe rule', async ({
    browser,
    page,
    context,
  }) => {
    await reset(browser, 'confirm');
    await loginAsUser(context, data.host_pk);
    const held = await patchWithCsrf(
      context,
      `${API_URL}/events/${data.gated_event_pk}/`,
      { pre_cull_promotion: 'main_tier0_only' },
    );
    expect(held.ok(), await held.text()).toBeTruthy();
    const freed = await rowOf(context, data.upper_seated_pks[0]);
    const rejected = await postWithCsrf(
      context,
      `${API_URL}/events/signups/${freed.id}/reject/`,
      { reason: 'Dropped out' },
    );
    expect(rejected.ok(), await rejected.text()).toBeTruthy();

    const maybe = await rowOf(context, data.fill_maybe_pk);
    expect([maybe.status, maybe.placement, maybe.roster]).toEqual([
      'waitlisted',
      'fill',
      freed.roster,
    ]);

    await openWaitlist(page);
    const panel = page.locator('[role="tabpanel"][data-state="active"]');
    await panel.getByTestId(`approve-signup-${maybe.id}`).click();
    await page.getByTestId('mmr-modal-approve').click();
    const confirmBox = page.getByRole('alertdialog', {
      name: 'Confirm approval',
    });
    await confirmBox
      .getByRole('textbox', { name: /^Reason/ })
      .fill('Short a player');
    await confirmBox.getByTestId('mmr-confirm-approve').click();

    const dialog = page.getByTestId('override-warning-dialog');
    await expect(dialog).toBeVisible();
    expect(await violationCodes(page)).toEqual(['maybe_forced_main']);
    await expect(dialog.getByTestId('override-reason')).toHaveValue(
      'Short a player',
    );
    await dialog.getByTestId('override-confirm').click();
    await expect(dialog).not.toBeVisible();

    const approved = await rowOf(context, data.fill_maybe_pk);
    expect([approved.status, approved.placement, approved.roster]).toEqual([
      'approved',
      'main',
      freed.roster,
    ]);
  });

  test('the sorted member sees no override details', async ({
    browser,
    page,
    context,
  }) => {
    await reset(browser, 'confirm');
    await loginAsUser(context, data.host_pk);
    const target = await rowOf(context, data.awaiting_sort_pk);
    const sort = await openSort(page, target.id, data.upper_roster_key);
    await sort.getByTestId('sort-force-main').click();
    await sort.getByTestId('sort-confirm').click();
    const dialog = page.getByTestId('override-warning-dialog');
    await dialog.getByTestId('override-reason').fill('Finals stand-in');
    await dialog.getByTestId('override-confirm').click();
    await expect(dialog).not.toBeVisible();
    await expect(sort).not.toBeVisible();

    await context.clearCookies();
    await loginAsUser(context, data.awaiting_sort_pk);
    await visitAndWaitForHydration(page, `/events/${data.gated_event_pk}`);
    await page.getByTestId('event-tab-signups').click();
    await expect(page.getByTestId('event-tab-history')).toHaveCount(0);
    await expect(page.getByTestId(/^sort-signup-/)).toHaveCount(0);
    await expect(page.getByTestId('signup-history-rules-chip')).toHaveCount(0);
    await expect(page.getByText('Finals stand-in')).toHaveCount(0);
    await expect(page.getByText(/overrode|override/i)).toHaveCount(0);
  });
});
