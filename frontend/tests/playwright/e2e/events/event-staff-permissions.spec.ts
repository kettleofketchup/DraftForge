import {
  expect,
  getEventsTestData,
  loginEventAdmin,
  loginEventLeagueStaff,
  postWithCsrf,
  resetEventsData,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';

test.describe('Event staff permissions — league staff @cicd', () => {
  test.beforeEach(async ({ context }) => {
    await resetEventsData(context);
  });

  test('league staff sees admin actions but not Edit on Events Test League event', async ({
    page,
    context,
  }) => {
    const eventInfo = await getEventsTestData(context);
    await loginEventLeagueStaff(context);

    const orgLoaded = page.waitForResponse(/\/api\/organizations\/\d+\/$/);
    await page.goto(`/events/${eventInfo.pk}`);
    await orgLoaded;

    // Desktop admin row visible (state SIGNUPS_OPEN by default after resetEventsData)
    await expect(page.getByTestId('event-start-rollcall-btn')).toBeVisible();

    // Admin-add button on the Signups tab
    await page.getByRole('tab', { name: /signups/i }).click();
    await expect(page.getByTestId('admin-add-signup-btn')).toBeVisible();

    // Only organization staff can save the edit form.
    await expect(page.getByTestId('event-edit-btn')).toHaveCount(0);

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId('event-admin-actions-mobile').click();
    const menu = page.getByTestId('event-admin-actions-mobile-menu');
    await expect(
      menu.getByRole('menuitem', { name: 'Start Roll Call' }),
    ).toBeVisible();
    await expect(menu.getByRole('menuitem', { name: 'Edit' })).toHaveCount(0);
  });

  test('organization admin opens Edit from both layouts', async ({
    page,
    context,
  }) => {
    const eventInfo = await getEventsTestData(context);
    await loginEventAdmin(context);
    await visitAndWaitForHydration(page, `/events/${eventInfo.pk}`);

    const modal = page.getByTestId('edit-event-modal');
    await page.getByTestId('event-edit-btn').click();
    await expect(modal).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(modal).toBeHidden();

    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByTestId('event-admin-actions-mobile').click();
    await page.getByRole('menuitem', { name: 'Edit' }).click();
    await expect(modal).toBeVisible();
  });

  test('league staff can reopen signups from roll_call', async ({
    page,
    context,
  }) => {
    const eventInfo = await getEventsTestData(context);
    await loginEventLeagueStaff(context);

    // Force the event into ROLL_CALL via the CSRF-aware helper.
    await postWithCsrf(
      context,
      `${API_URL}/events/${eventInfo.pk}/start_roll_call/`,
    );

    await page.goto(`/events/${eventInfo.pk}`);
    await expect(page.getByTestId('event-state-badge')).toHaveText(
      /Roll Call/i,
    );

    await page.getByTestId('event-reopen-signups-btn').click();

    const [response] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.url().includes(`/events/${eventInfo.pk}/reopen_signups/`) &&
          r.request().method() === 'POST',
      ),
      page
        .getByRole('button', { name: /^Reopen Signups$/ })
        .last()
        .click(),
    ]);
    expect(response.status()).toBe(200);
    await expect(page.getByTestId('event-state-badge')).toHaveText(
      /Signups Open/i,
    );
  });
});
