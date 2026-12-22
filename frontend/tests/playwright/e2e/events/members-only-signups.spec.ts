/**
 * Members-only signups: the host limits an event to organization members in
 * the edit form, and a non-member is refused on the web with how to join and
 * no signup row.
 *
 * Uses the isolated "Members Only Org" data (backend
 * tests.data.members_only_signups), reset once in beforeAll.
 */

import { expect, test } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import {
  resetMembersOnlySignupsData,
  type MembersOnlySignupsData,
} from '../../fixtures/members-only-signups';
import { signupsFor } from '../../fixtures/signup-refusals';

test.describe.configure({ mode: 'default' });

let data: MembersOnlySignupsData;

test.describe('Members-only signups (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetMembersOnlySignupsData(context);
    await context.close();
  });

  test('host requires membership; a non-member is refused with how to join', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    await page.goto(`/events/${data.event_pk}`);
    await page.getByTestId('event-edit-btn').click();
    const modal = page.getByTestId('edit-event-modal');
    await modal.getByTestId('edit-event-tab-approval').click();
    await modal.getByTestId('membership-requirement').click();
    await page.getByTestId('membership-requirement-org_member').click();
    await expect(modal.getByTestId('membership-requirement')).toContainText(
      'Organization members',
    );
    await modal.getByTestId('form-dialog-submit').click();
    await expect(modal).not.toBeVisible({ timeout: 10000 });

    const saved = await context.request.get(
      `${API_URL}/events/${data.event_pk}/`,
    );
    expect(saved.ok()).toBe(true);
    expect((await saved.json()).membership_requirement).toBe('org_member');

    await context.clearCookies();
    await loginAsUser(context, data.user_pk);
    await page.goto(`/events/${data.event_pk}`);
    await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
    await page.getByTestId('event-signup-btn').click();

    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'refused');
    await expect(
      dialog.getByTestId('signup-reason-not_a_member'),
    ).toContainText(
      `Only members of ${data.org_name} can sign up for this event.`,
    );
    await expect(
      dialog.getByTestId('signup-reason-action-not_a_member-join_org'),
    ).toHaveAttribute('href', `/organizations/${data.org_pk}`);
    await expect(
      dialog.getByTestId('signup-reason-action-not_a_member-contact_host'),
    ).toHaveAttribute('href', `/user/${data.host_pk}`);
    expect(await signupsFor(context, data.event_pk, data.user_pk)).toEqual([]);
  });
});
