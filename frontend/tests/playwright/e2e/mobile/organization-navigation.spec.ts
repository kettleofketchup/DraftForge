import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { resetOrgNavigation } from '../../fixtures/org-navigation';

test('phone organization drawer and searchable settings save persist @cicd', async ({
  page,
  context,
  request,
}) => {
  const data = await resetOrgNavigation(request);
  await loginAsUser(context, data.users.admin.pk);
  await visitAndWaitForHydration(page, `/organizations/${data.org.pk}`);
  await expect(page.getByTestId('org-page-sidebar')).toHaveCount(0);
  await page.getByTestId('org-section-launcher').click();
  await page.getByTestId('org-section-search-mobile').fill('members');
  await page.getByTestId('org-section-mobile-users').click();
  await expect(page.getByTestId('org-section-launcher')).toContainText('Users');
  await expect(page).toHaveURL(/tab=users/);
  await expect(page.getByTestId('org-section-drawer')).toHaveCount(0);

  await page.getByTestId('org-section-launcher').click();
  await page.getByTestId('org-section-search-mobile').fill('discord');
  await expect(page.getByTestId('org-settings-nav-discord')).toBeVisible();
  await page.getByTestId('org-section-search-mobile').fill('');
  await page.getByTestId('org-settings-button').click();
  await expect(page.getByTestId('org-section-drawer')).toHaveCount(0);
  await page.getByTestId('org-settings-nav-toggle').click();
  const search = page.getByTestId('org-settings-search');
  await search.fill('description');
  await page.getByTestId('org-settings-search-hit').first().click();
  await expect(page.getByTestId('org-settings-sidebar')).toHaveCount(0);
  await expect(page.getByTestId('org-description-input')).toBeFocused();
  await expect(page.getByTestId('org-description-input')).toBeInViewport();
  const text = 'Saved from a touch-device settings search';
  await page.getByTestId('org-description-input').fill(text);
  const saved = page.waitForResponse(
    (resp) =>
      resp.request().method() === 'PATCH' &&
      resp.url().endsWith(`/organizations/${data.org.pk}/`),
  );
  await page.getByTestId('org-settings-save').click();
  expect((await saved).ok()).toBe(true);
  await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId('org-description-input')).toHaveValue(text);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});
