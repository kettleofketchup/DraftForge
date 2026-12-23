/**
 * Staff placement overrides eligibility (#508): adding an eligible member is
 * one step; adding an ineligible one lists every rule it overrides and needs
 * a reason, which History records. The placed member sees none of it.
 *
 * Uses the isolated "Staff Placement Org" data (backend
 * tests.data.staff_placement), reset before each test.
 */

import type { Page } from '@playwright/test';
import { expect, test, visitAndWaitForHydration } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { signupsFor } from '../../fixtures/signup-refusals';
import {
  resetStaffPlacementData,
  type StaffPlacementData,
} from '../../fixtures/staff-placement';
import { searchUser, waitForAddUserModal } from '../../helpers/add-user';

test.describe.configure({ mode: 'default' });

let data: StaffPlacementData;

async function openAddUser(page: Page, username: string): Promise<void> {
  await visitAndWaitForHydration(page, `/events/${data.event_pk}`);
  await page.getByTestId('event-tab-signups').click();
  await page.getByTestId('admin-add-signup-btn').click();
  await waitForAddUserModal(page);
  await searchUser(page, username);
  await page.getByTestId(`add-user-btn-${username}`).click();
}

test.describe('Staff placement overrides (@cicd)', () => {
  test.beforeEach(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetStaffPlacementData(context);
    await context.close();
  });

  test('an eligible member is added in one step', async ({ page, context }) => {
    await loginAsUser(context, data.host_pk);
    await openAddUser(page, data.member_username);

    await expect(page.getByText(/^Added /).first()).toBeVisible();
    await expect(page.getByTestId('override-warning-dialog')).toHaveCount(0);
    expect(await signupsFor(context, data.event_pk, data.member_pk)).toEqual([
      expect.objectContaining({ status: 'approved' }),
    ]);
  });

  test('an ineligible member needs every overridden rule confirmed with a reason', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    await openAddUser(page, data.outsider_username);

    const dialog = page.getByTestId('override-warning-dialog');
    await expect(dialog).toBeVisible();
    await expect(
      dialog.getByTestId('override-violation-not_a_member-0'),
    ).toContainText('Members only');
    await expect(
      dialog.getByTestId('override-violation-steam_id_missing-1'),
    ).toContainText('Steam friend ID missing');
    await expect(dialog.getByTestId('override-blocking-badge')).toHaveCount(0);
    await dialog.evaluate((el) =>
      Promise.all(el.getAnimations({ subtree: true }).map((a) => a.finished)),
    );
    await dialog.screenshot({
      path: 'test-results/staff-placement-override-dialog.png',
    });

    await dialog.getByTestId('override-confirm').click();
    await expect(dialog).toContainText('A reason is required');
    expect(await signupsFor(context, data.event_pk, data.outsider_pk)).toEqual(
      [],
    );

    await dialog.getByTestId('override-reason').fill('Guest caster for finals');
    await dialog.getByTestId('override-confirm').click();
    await expect(dialog).not.toBeVisible();
    await expect(page.getByText(/^Added /).first()).toBeVisible();
    expect(await signupsFor(context, data.event_pk, data.outsider_pk)).toEqual([
      expect.objectContaining({ status: 'approved' }),
    ]);

    await page.keyboard.press('Escape');
    await page.getByTestId('event-tab-history').click();
    const row = page
      .getByTestId(/^signup-history-row-\d+$/)
      .filter({ hasText: 'Guest caster for finals' });
    await expect(row.getByTestId('signup-history-reason')).toContainText(
      'Guest caster for finals',
    );
    await expect(row.getByTestId('signup-history-rules-chip')).toHaveText(
      'Overrode 2 rules',
    );
    await page.screenshot({
      path: 'test-results/staff-placement-override-history.png',
    });
  });

  test('cancelling the override adds nobody', async ({ page, context }) => {
    await loginAsUser(context, data.host_pk);
    await openAddUser(page, data.outsider_username);

    const dialog = page.getByTestId('override-warning-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    await expect(dialog).not.toBeVisible();
    await expect(
      page.getByText('Not added: the override was cancelled.'),
    ).toBeVisible();
    expect(await signupsFor(context, data.event_pk, data.outsider_pk)).toEqual(
      [],
    );
  });

  test('the placed member sees no override details', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    await openAddUser(page, data.outsider_username);
    const dialog = page.getByTestId('override-warning-dialog');
    await dialog.getByTestId('override-reason').fill('Guest caster');
    await dialog.getByTestId('override-confirm').click();
    await expect(dialog).not.toBeVisible();

    await context.clearCookies();
    await loginAsUser(context, data.outsider_pk);
    await visitAndWaitForHydration(page, `/events/${data.event_pk}`);
    await page.getByTestId('event-tab-signups').click();
    await expect(page.getByTestId('event-tab-history')).toHaveCount(0);
    await expect(page.getByTestId('admin-add-signup-btn')).toHaveCount(0);
    await expect(page.getByTestId('signup-history-rules-chip')).toHaveCount(0);
    await expect(page.getByText('Guest caster')).toHaveCount(0);
    await expect(page.getByText(/overrode|override/i)).toHaveCount(0);
  });
});
