/**
 * A roll call row selects itself on pointerdown, and only the selected row's buttons carry a
 * hotkey badge. Clicking a button in an unselected row therefore adds the badge mid-click; the
 * button must keep its label mounted so the first click still fires.
 */

import type { BrowserContext, Page } from '@playwright/test';
import {
  expect,
  getEventsTestData,
  loginEventAdmin,
  loginEventPlayer,
  loginEventPlayer4,
  postWithCsrf,
  resetEventsData,
  test,
  visitAndWaitForHydration,
  type EventInfo,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';

let eventInfo: EventInfo;

async function openRollCallWithTwoApproved(
  context: BrowserContext,
  page: Page,
): Promise<void> {
  for (const login of [loginEventPlayer, loginEventPlayer4]) {
    await login(context);
    const resp = await postWithCsrf(
      context,
      `${API_URL}/events/${eventInfo.pk}/signup/`,
      { intent: 'rsvp' },
    );
    expect(resp.ok()).toBeTruthy();
  }

  await loginEventAdmin(context);
  const signupsResp = await context.request.get(
    `${API_URL}/events/signups/?event=${eventInfo.pk}`,
  );
  const signups: { id: number; status: string }[] = await signupsResp.json();
  expect(signups.length).toBeGreaterThanOrEqual(2);
  for (const s of signups) {
    if (s.status === 'rsvp' || s.status === 'pending_approval') {
      const resp = await postWithCsrf(
        context,
        `${API_URL}/events/signups/${s.id}/approve/`,
      );
      expect(resp.ok()).toBeTruthy();
    }
  }

  await visitAndWaitForHydration(page, `/events/${eventInfo.pk}`);
  await page.getByTestId('event-start-rollcall-btn').click();
  await page
    .getByRole('alertdialog')
    .getByRole('button', { name: /start roll call/i })
    .click();
  await page.waitForURL(/\/rollcall\//);
}

test.describe.serial('Roll call hotkey buttons (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    eventInfo = await getEventsTestData(context);
    await context.close();
  });

  test.beforeEach(async ({ context }) => {
    await resetEventsData(context);
  });

  test('the first click on an unselected row button fires', async ({
    context,
    page,
  }) => {
    await openRollCallWithTwoApproved(context, page);
    const awaiting = page
      .getByTestId('rollcall-awaiting-section')
      .locator('xpath=..')
      .locator('[data-rollcall-row]');
    await expect(awaiting).toHaveCount(2);
    const secondId = await awaiting.nth(1).getAttribute('data-rollcall-row');
    const second = page.getByTestId(`rollcall-row-${secondId}`);
    await expect(second).not.toHaveAttribute('data-focused', 'true');

    const confirm = second.getByTestId('rollcall-confirm-btn');
    await expect(confirm).not.toHaveAttribute('data-hotkey');
    await confirm.getByText('Confirm', { exact: true }).click();

    await expect(page.getByTestId('rollcall-confirm-summary')).toBeVisible();
    await expect(second).toHaveAttribute('data-focused', 'true');
    await expect(confirm).toHaveAttribute('data-hotkey', '1');
    await expect(confirm).toHaveAttribute('aria-keyshortcuts', '1');
    // The keycap paints, but stays out of the accessible name.
    expect(
      await confirm.evaluate((el) => getComputedStyle(el, '::before').content),
    ).toContain('1');
    // The open dialog hides the page from the accessibility tree.
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('rollcall-confirm-summary')).toHaveCount(0);
    await expect(confirm).toHaveAccessibleName('Confirm');
  });
});
