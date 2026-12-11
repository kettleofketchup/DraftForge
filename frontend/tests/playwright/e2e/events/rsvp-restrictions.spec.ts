/**
 * Member RSVP restrictions: org staff add and lift a restriction from the
 * members tab (history stays), and a restricted member who tries to sign up
 * is refused with a one-click "Sign up as Maybe".
 *
 * Uses the isolated "RSVP Restrictions Org" data (backend
 * tests.data.rsvp_restrictions), reset once in beforeAll.
 */

import { expect, test } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import {
  resetRsvpRestrictionsData,
  type RsvpRestrictionsData,
} from '../../fixtures/rsvp-restrictions';
import { signupsFor } from '../../fixtures/signup-refusals';

test.describe.configure({ mode: 'default' });

let data: RsvpRestrictionsData;

test.describe('Member RSVP restrictions (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetRsvpRestrictionsData(context);
    await context.close();
  });

  test('staff add and lift a restriction; history is kept', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    await page.goto(`/organizations/${data.org_pk}?tab=users`);

    const restrictedCard = page.getByTestId('usercard-rr_restricted');
    await expect(
      restrictedCard.getByTestId('rsvp-restriction-badge'),
    ).toBeVisible();

    const card = page.getByTestId('usercard-rr_member');
    await expect(card).toBeVisible();
    await expect(card.getByTestId('rsvp-restriction-badge')).toHaveCount(0);

    await card.getByTestId(`rsvp-restriction-open-${data.member_pk}`).click();
    const dialog = page.getByTestId('rsvp-restriction-dialog');
    await expect(dialog).toBeVisible();
    await dialog
      .getByTestId('rsvp-restriction-reason')
      .fill('Synthetic: missed two check-ins');
    const submit = dialog.getByTestId('rsvp-restriction-submit');
    await expect(submit).toHaveText('Add restriction');
    await submit.click();
    await expect(dialog).toBeHidden();
    await expect(card.getByTestId('rsvp-restriction-badge')).toBeVisible();

    await card.getByTestId(`rsvp-restriction-open-${data.member_pk}`).click();
    await expect(dialog.getByTestId('rsvp-restriction-active')).toContainText(
      'Synthetic: missed two check-ins',
    );
    await expect(submit).toHaveText('Lift restriction');
    await submit.click();
    await expect(dialog).toBeHidden();
    await expect(card.getByTestId('rsvp-restriction-badge')).toHaveCount(0);

    await card.getByTestId(`rsvp-restriction-open-${data.member_pk}`).click();
    const history = dialog.getByTestId('rsvp-restriction-history');
    await expect(history.locator('[data-active="false"]')).toHaveCount(1);
    await expect(history).toContainText('Synthetic: missed two check-ins');
    await expect(submit).toHaveText('Add restriction');
  });

  test('a restricted member is offered Sign up as Maybe', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.restricted_pk);
    await page.goto(`/events/${data.event_pk}`);
    await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
    await page.getByTestId('event-signup-btn').click();

    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'refused');
    await expect(
      dialog.getByTestId('signup-reason-rsvp_restricted'),
    ).toContainText('limited to Maybe');
    expect(
      await signupsFor(context, data.event_pk, data.restricted_pk),
    ).toEqual([]);

    await dialog
      .getByTestId('signup-reason-action-rsvp_restricted-sign_up_maybe')
      .click();
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId('event-cancel-tentative-btn')).toBeVisible();
    await expect
      .poll(async () =>
        (await signupsFor(context, data.event_pk, data.restricted_pk)).map(
          (row) => row.status,
        ),
      )
      .toEqual(['tentative']);

    await loginAsUser(context, data.host_pk);
    await page.goto(`/events/${data.event_pk}`);
    await page.getByTestId('event-tab-tentative').click();
    await expect(
      page.getByRole('tabpanel').getByTestId('rsvp-restriction-badge'),
    ).toBeVisible();
  });
});
