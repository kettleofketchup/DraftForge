/**
 * Actionable signup refusals on the web: an event set to refuse ineligible
 * signups explains every unmet rule with the steps that fix it, on both the
 * direct (no form) path and the signup form, and creates no signup row.
 *
 * Uses the isolated "Signup Refusals Org" data (backend
 * tests.data.signup_refusals), reset once in beforeAll; each test owns its own
 * player and event.
 */

import type { BrowserContext, Page } from '@playwright/test';
import { expect, test } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import { postWithCsrf } from '../../fixtures/events';
import {
  resetSignupRefusalsData,
  signupsFor,
  type RefusalScenario,
  type SignupRefusalsData,
} from '../../fixtures/signup-refusals';

test.describe.configure({ mode: 'default' });

let data: SignupRefusalsData;

async function openEvent(
  page: Page,
  context: BrowserContext,
  scenario: RefusalScenario,
): Promise<void> {
  await loginAsUser(context, scenario.user_pk);
  await page.goto(`/events/${scenario.event_pk}`);
  await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
}

test.describe('Actionable signup refusals (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetSignupRefusalsData(context);
    await context.close();
  });

  test('explains every failed rule with its fixes on the direct path', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.multi;
    await openEvent(page, context, scenario);
    await page.getByTestId('event-signup-btn').click();

    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'refused');
    for (const code of [
      'mmr_unverified',
      'profile_incomplete',
      'below_min_mmr',
    ]) {
      await expect(dialog.getByTestId(`signup-reason-${code}`)).toBeVisible();
    }
    await expect(
      dialog.getByTestId('signup-reason-action-mmr_unverified-open_ticket'),
    ).toHaveAttribute(
      'href',
      `https://discord.com/channels/${data.guild_id}/${data.channel_id}`,
    );
    await expect(
      dialog.getByTestId('signup-reason-action-mmr_unverified-contact_host'),
    ).toHaveAttribute('href', `/user/${data.host_pk}`);
    await expect(
      dialog.getByTestId(
        'signup-reason-action-profile_incomplete-update_profile',
      ),
    ).toHaveAttribute('href', '/profile');
    expect(
      await signupsFor(context, scenario.event_pk, scenario.user_pk),
    ).toEqual([]);
  });

  test('a corrected profile signs up on retry; no channel still offers the host', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.fixable;
    await openEvent(page, context, scenario);
    await page.getByTestId('event-signup-btn').click();

    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(
      dialog.getByTestId('signup-reason-profile_incomplete'),
    ).toBeVisible();
    await expect(
      dialog.getByTestId(
        'signup-reason-action-profile_incomplete-contact_host',
      ),
    ).toBeVisible();
    await expect(
      dialog.getByTestId('signup-reason-action-profile_incomplete-open_ticket'),
    ).toHaveCount(0);
    expect(
      await signupsFor(context, scenario.event_pk, scenario.user_pk),
    ).toEqual([]);
    await dialog.getByTestId('signup-feedback-done').click();
    await expect(dialog).toHaveCount(0);

    const fixed = await postWithCsrf(context, `${API_URL}/profile_update`, {
      nickname: 'Refusal Fixer',
    });
    expect(fixed.ok()).toBe(true);

    await page.getByTestId('event-signup-btn').click();
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible();
    await expect(page.getByTestId('signup-feedback-dialog')).toHaveCount(0);
    const rows = await signupsFor(context, scenario.event_pk, scenario.user_pk);
    expect(rows).toHaveLength(1);
  });

  test('the signup form keeps its input and lists the refusal', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.modal;
    await openEvent(page, context, scenario);
    await page.getByTestId('event-signup-btn').click();

    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    const friendId = modal.getByTestId('signup-friend-id');
    await friendId.fill('391009905');
    await modal.getByTestId('event-signup-submit-btn').click();

    const summary = modal.getByTestId('signup-refusal-summary');
    await expect(summary).toBeVisible();
    await expect(summary).toBeFocused();
    await expect(
      summary.getByTestId('signup-reason-profile_incomplete'),
    ).toBeVisible();
    await expect(
      summary.getByTestId(
        'signup-reason-action-profile_incomplete-open_ticket',
      ),
    ).toBeVisible();
    await expect(
      summary.getByTestId(
        'signup-reason-action-profile_incomplete-contact_host',
      ),
    ).toHaveCount(0);
    await expect(friendId).toHaveValue('391009905');
    expect(
      await signupsFor(context, scenario.event_pk, scenario.user_pk),
    ).toEqual([]);
  });

  test('the default policy holds the RSVP for staff and says why', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.pending;
    await openEvent(page, context, scenario);
    await page.getByTestId('event-signup-btn').click();

    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'pending');
    await expect(
      dialog.getByTestId('signup-reason-profile_incomplete'),
    ).toBeVisible();
    const rows = await signupsFor(context, scenario.event_pk, scenario.user_pk);
    expect(rows.map((row) => row.status)).toEqual(['pending_approval']);
  });

  test('manual approval keeps an eligible RSVP waiting without a refusal', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.manual;
    await openEvent(page, context, scenario);
    await page.getByTestId('event-signup-btn').click();

    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible();
    await expect(page.getByTestId('signup-feedback-dialog')).toHaveCount(0);
    const rows = await signupsFor(context, scenario.event_pk, scenario.user_pk);
    expect(rows.map((row) => row.status)).toEqual(['rsvp']);
  });
});
