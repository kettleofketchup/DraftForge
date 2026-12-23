/**
 * On-behalf signups: the host turns the setting off and on in the Eligibility
 * tab, a member signs up another member, and a member who hasn't finished
 * their profile is refused with their own reasons and no signup row. The
 * Discord signup post's link (?signup_for=1) opens the picker directly.
 *
 * Uses the isolated "On Behalf Org" data (backend tests.data.on_behalf_signups),
 * reset once in beforeAll.
 */

import { expect, test } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import {
  resetOnBehalfSignupsData,
  type OnBehalfSignupsData,
} from '../../fixtures/on-behalf-signups';
import { signupsFor } from '../../fixtures/signup-refusals';

test.describe.configure({ mode: 'default' });

let data: OnBehalfSignupsData;

test.describe('On-behalf signups (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetOnBehalfSignupsData(context);
    await context.close();
  });

  test('host toggles the setting in the Eligibility tab', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    const toggle = async (expected: boolean) => {
      await page.goto(`/events/${data.event_pk}`);
      await page.getByTestId('event-edit-btn').click();
      const modal = page.getByTestId('edit-event-modal');
      await modal.getByTestId('edit-event-tab-approval').click();
      const box = modal.getByTestId('signup-rules-allow_on_behalf_signups');
      await expect(box).toBeChecked({ checked: !expected });
      await box.click();
      await modal.getByTestId('form-dialog-submit').click();
      await expect(modal).not.toBeVisible({ timeout: 10000 });
      const saved = await context.request.get(
        `${API_URL}/events/${data.event_pk}/`,
      );
      expect((await saved.json()).allow_on_behalf_signups).toBe(expected);
    };
    await toggle(false);
    await page.goto(`/events/${data.event_pk}`);
    await expect(page.getByTestId('event-signup-btn')).toBeVisible();
    await expect(page.getByTestId('on-behalf-signup-open')).toHaveCount(0);
    await toggle(true);
  });

  test('a member signs up another member', async ({ page, context }) => {
    await loginAsUser(context, data.actor_pk);
    await page.goto(`/events/${data.event_pk}`);
    await page.getByTestId('on-behalf-signup-open').click();
    await page
      .getByTestId('on-behalf-signup-search')
      .fill(data.ready_name.slice(0, 5));
    await page.getByTestId(`on-behalf-signup-option-${data.ready_pk}`).click();
    await expect(page.getByTestId('on-behalf-signup-target')).toContainText(
      data.ready_name,
    );
    await page.getByTestId('on-behalf-signup-confirm').click();
    await expect(page.getByText(`Signed up ${data.ready_name}`)).toBeVisible();
    await expect(page.getByTestId('on-behalf-signup-dialog')).toHaveCount(0);

    const rows = await signupsFor(context, data.event_pk, data.ready_pk);
    expect(rows.map((r) => r.status)).toEqual(['approved']);
    expect(await signupsFor(context, data.event_pk, data.actor_pk)).toEqual([]);
  });

  test('the Discord link opens the picker', async ({ page, context }) => {
    await loginAsUser(context, data.actor_pk);
    await page.goto(`/events/${data.event_pk}?signup_for=1`);
    await expect(page.getByTestId('on-behalf-signup-dialog')).toBeVisible();
    await expect(page.getByTestId('on-behalf-signup-search')).toBeVisible();
    await expect(page).not.toHaveURL(/signup_for=/);
  });

  test('an incomplete member is refused with their reasons', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.actor_pk);
    await page.goto(`/events/${data.event_pk}`);
    await page.getByTestId('on-behalf-signup-open').click();
    await page
      .getByTestId('on-behalf-signup-search')
      .fill(data.incomplete_name.slice(0, 5));
    await page
      .getByTestId(`on-behalf-signup-option-${data.incomplete_pk}`)
      .click();
    await page.getByTestId('on-behalf-signup-confirm').click();

    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'refused');
    await expect(dialog).toContainText(
      `We couldn't sign up ${data.incomplete_name}`,
    );
    await expect(
      dialog.getByTestId('signup-reason-profile_incomplete'),
    ).toContainText(
      `${data.incomplete_name} needs to finish their game profile`,
    );
    await expect(
      dialog.getByTestId('signup-reason-steam_id_missing'),
    ).toContainText(
      `${data.incomplete_name} needs to add their Steam Friend ID`,
    );
    expect(
      await signupsFor(context, data.event_pk, data.incomplete_pk),
    ).toEqual([]);
  });
});
