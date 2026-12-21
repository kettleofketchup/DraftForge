/**
 * Sign-up windows by rank: a member waits for their own window while a
 * contributor signs up early, and a sign-up during roll call joins the
 * waitlist when sign-ups stay open until the event ends.
 *
 * Uses the isolated "Signup Windows Org" data (backend
 * tests.data.signup_windows), reset once in beforeAll; each test owns its own
 * member and event.
 */

import type { BrowserContext, Page } from '@playwright/test';
import { expect, test } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { signupsFor } from '../../fixtures/signup-refusals';
import {
  resetSignupWindowsData,
  type SignupWindowsData,
} from '../../fixtures/signup-windows';

test.describe.configure({ mode: 'default' });

let data: SignupWindowsData;

async function openEvent(
  page: Page,
  context: BrowserContext,
  userPk: number,
  eventPk: number,
): Promise<void> {
  await loginAsUser(context, userPk);
  await page.goto(`/events/${eventPk}`);
  await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
}

test.describe('Sign-up windows (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetSignupWindowsData(context);
    await context.close();
  });

  test('a member waits for their own window and is told when it opens', async ({
    page,
    context,
  }) => {
    await openEvent(page, context, data.member_pk, data.early_event_pk);
    await expect(page.getByTestId('signup-window-notice')).toBeVisible();

    await page.getByTestId('event-signup-btn').click();
    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'refused');
    await expect(
      dialog.getByTestId(
        'signup-reason-action-signup_window_not_open-wait_until',
      ),
    ).toContainText('Sign-ups open for you');
    expect(
      await signupsFor(context, data.early_event_pk, data.member_pk),
    ).toEqual([]);
  });

  test('a contributor signs up in their early window', async ({
    page,
    context,
  }) => {
    await openEvent(page, context, data.contributor_pk, data.early_event_pk);
    await expect(page.getByTestId('signup-window-notice')).toHaveCount(0);

    await page.getByTestId('event-signup-btn').click();
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible();
    const rows = await signupsFor(
      context,
      data.early_event_pk,
      data.contributor_pk,
    );
    expect(rows).toHaveLength(1);
    expect(rows[0].status).not.toBe('waitlisted');
  });

  test('a sign-up during roll call joins the waitlist', async ({
    page,
    context,
  }) => {
    await openEvent(page, context, data.late_pk, data.late_event_pk);

    await page.getByTestId('event-signup-btn').click();
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible();
    const rows = await signupsFor(context, data.late_event_pk, data.late_pk);
    expect(rows.map((row) => row.status)).toEqual(['waitlisted']);
  });
});
