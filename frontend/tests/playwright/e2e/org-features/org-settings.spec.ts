import { devices, type Page } from '@playwright/test';

import {
  expect,
  loginOrgFeatures,
  resetOrgFeatures,
  test,
  visitAndWaitForHydration,
  type OrgFeaturesTestData,
} from '../../fixtures';

async function expectNoSettingsAccess(page: Page): Promise<void> {
  await expect(
    page.getByRole('tabpanel', { name: 'Leagues', exact: true }),
  ).toBeVisible();
  await expect(page).not.toHaveURL(/settings=/);
  await expect(page.getByTestId('org-settings-button')).toHaveCount(0);
  await expect(page.getByTestId('org-settings-modal')).toHaveCount(0);
}

test.describe('Org features: settings modal @cicd', () => {
  let data: OrgFeaturesTestData;

  test.beforeEach(async ({ request, context }) => {
    data = await resetOrgFeatures(request);
    await loginOrgFeatures(context, 'admin');
  });

  test('admin saves and reloads settings @cicd', async ({ page }) => {
    const pk = data.orgs.features.pk;
    await visitAndWaitForHydration(
      page,
      `/organizations/${pk}?settings=staff-placement`,
    );

    await expect(page.getByTestId('org-settings-modal')).toBeVisible();
    await expect(
      page.getByTestId('org-settings-tab-staff-placement'),
    ).toHaveAttribute('data-state', 'active');
    const policy = page.getByTestId('org-settings-policy-select');
    await expect(policy).toHaveText('Silent');
    await policy.click();
    await page.getByTestId('org-settings-policy-option-confirm').click();
    await expect(policy).toHaveText('Confirm');

    const overCapacity = page.getByTestId('org-settings-code-over_capacity');
    await expect(overCapacity).toBeChecked();
    await overCapacity.uncheck();

    const saved = page.waitForResponse(
      (resp) =>
        resp.request().method() === 'PATCH' &&
        resp.url().includes(`/organizations/${pk}/settings/`),
    );
    await page.getByTestId('org-settings-save').click();
    expect((await saved).status()).toBe(200);
    await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0);
    await expect(page.getByTestId('org-settings-modal')).toBeVisible();

    await page.reload();
    await expect(page.getByTestId('org-settings-modal')).toBeVisible();
    await page.getByTestId('org-settings-tab-staff-placement').click();
    await expect(page.getByTestId('org-settings-policy-select')).toHaveText(
      'Confirm',
    );
    await expect(
      page.getByTestId('org-settings-code-over_capacity'),
    ).not.toBeChecked();
    await expect(
      page.getByTestId('org-settings-code-gate_outside'),
    ).toBeChecked();
  });

  test('admin edits the organization profile on the settings modal @cicd', async ({
    page,
  }) => {
    const pk = data.orgs.features.pk;
    await page.setViewportSize({ width: 1920, height: 1080 });
    await visitAndWaitForHydration(page, `/organizations/${pk}`);
    // The cog opens the settings modal on the General section.
    await page.getByTestId('org-settings-button').click();
    await expect(page.getByTestId('org-settings-modal')).toBeVisible();
    await expect(page.getByTestId('org-settings-tab-general')).toHaveAttribute(
      'data-state',
      'active',
    );

    const description = page.getByTestId('org-description-input');
    for (const width of [1920, 1440]) {
      await page.setViewportSize({ width, height: 1080 });
      const sidebar = (await page
        .getByTestId('org-settings-sidebar')
        .boundingBox())!;
      const field = (await description.boundingBox())!;
      const gutter = field.x - (sidebar.x + sidebar.width);
      expect(gutter).toBeGreaterThanOrEqual(16);
      expect(gutter).toBeLessThanOrEqual(40);
      expect(field.width).toBeGreaterThanOrEqual(900);
      expect(field.width).toBeLessThanOrEqual(1024);
    }
    const text = `Profile edited ${Date.now()}`;
    await description.fill(text);
    const saved = page.waitForResponse(
      (resp) =>
        resp.request().method() === 'PATCH' &&
        resp.url().endsWith(`/organizations/${pk}/`),
    );
    await page.getByTestId('org-settings-save').click();
    expect((await saved).ok()).toBe(true);
    await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0);

    await page.reload();
    await expect(page.getByTestId('org-description-input')).toHaveValue(text);
  });

  test('org staff sees no settings cog and a settings link is stripped @cicd', async ({
    page,
    context,
  }) => {
    await loginOrgFeatures(context, 'staff');
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.orgs.features.pk}?settings=staff-placement`,
    );

    await expectNoSettingsAccess(page);
  });

  test('legacy tab=settings link opens the modal for an admin @cicd', async ({
    page,
  }) => {
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.orgs.features.pk}?tab=settings&section=staff-placement`,
    );
    await expect(page.getByTestId('org-settings-modal')).toBeVisible();
    await expect(page).toHaveURL(/settings=staff-placement/);
    await expect(page).not.toHaveURL(/tab=settings/);
  });

  test.describe('mobile @cicd', () => {
    const { defaultBrowserType: _browser, ...phone } = devices['iPhone 13'];
    test.use(phone);

    test('admin searches, switches and saves settings on a phone @cicd', async ({
      page,
    }) => {
      const pk = data.orgs.features.pk;
      await visitAndWaitForHydration(page, `/organizations/${pk}`);
      await page.getByTestId('org-section-launcher').click();
      await page.getByTestId('org-settings-button').click();
      await expect(page.getByTestId('org-settings-modal')).toBeVisible();
      const toggle = page.getByTestId('org-settings-nav-toggle');
      const drawer = page.getByTestId('org-settings-sidebar');
      await expect(drawer).toHaveCount(0);

      await toggle.click();
      const search = page.getByTestId('org-settings-search');
      await search.fill('placement');
      await expect(page.getByTestId('org-settings-tab-members')).toHaveCount(0);
      await page.getByTestId('org-settings-tab-staff-placement').click();
      await expect(drawer).toHaveCount(0);
      await expect(toggle).toContainText('Staff placement');
      const policy = page.getByTestId('org-settings-policy-select');
      await policy.click();
      await page.getByTestId('org-settings-policy-option-confirm').click();
      await expect(policy).toHaveText('Confirm');

      await toggle.click();
      await search.fill('');
      await page.getByTestId('org-settings-tab-general').click();
      await expect(drawer).toHaveCount(0);
      await expect(toggle).toContainText('General');
      const text = `Phone edit ${Date.now()}`;
      await page.getByTestId('org-description-input').fill(text);

      const saves = Promise.all([
        page.waitForResponse(
          (resp) =>
            resp.request().method() === 'PATCH' &&
            resp.url().endsWith(`/organizations/${pk}/`),
        ),
        page.waitForResponse(
          (resp) =>
            resp.request().method() === 'PATCH' &&
            resp.url().includes(`/organizations/${pk}/settings/`),
        ),
      ]);
      await page.getByTestId('org-settings-save').click();
      for (const resp of await saves) expect(resp.ok()).toBe(true);
      await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0);
      expect(
        await page.evaluate(
          () =>
            document.documentElement.scrollWidth <=
            document.documentElement.clientWidth,
        ),
      ).toBe(true);

      await page.reload();
      await expect(page.getByTestId('org-settings-modal')).toBeVisible();
      await expect(page.getByTestId('org-description-input')).toHaveValue(text);
      await toggle.click();
      await page.getByTestId('org-settings-tab-staff-placement').click();
      await expect(page.getByTestId('org-settings-policy-select')).toHaveText(
        'Confirm',
      );
    });

    test('admin sees the settings cog @cicd', async ({ page }) => {
      await visitAndWaitForHydration(
        page,
        `/organizations/${data.orgs.features.pk}`,
      );
      await page.getByTestId('org-section-launcher').click();
      await expect(page.getByTestId('org-settings-button')).toBeVisible();
    });

    test('staff has no settings cog @cicd', async ({ page, context }) => {
      await loginOrgFeatures(context, 'staff');
      await visitAndWaitForHydration(
        page,
        `/organizations/${data.orgs.features.pk}?settings=staff-placement`,
      );
      await expectNoSettingsAccess(page);
      await page.getByTestId('org-section-launcher').click();
      await expect(page.getByTestId('org-section-drawer')).toBeVisible();
      await expect(page.getByTestId('org-settings-button')).toHaveCount(0);
    });

    test('section drawer switches sections and keeps unsaved edits @cicd', async ({
      page,
    }) => {
      await visitAndWaitForHydration(
        page,
        `/organizations/${data.orgs.features.pk}?settings=general`,
      );
      await expect(page.getByTestId('org-settings-modal')).toBeVisible();
      const toggle = page.getByTestId('org-settings-nav-toggle');
      const drawer = page.getByTestId('org-settings-sidebar');
      await expect(drawer).toHaveCount(0);
      await expect(toggle).toContainText('General');

      await page.getByTestId('org-name-input').fill('Unsaved org name');
      await toggle.click();
      await expect(drawer).toBeVisible();
      await page.getByTestId('org-settings-tab-discord').click();
      await expect(drawer).toHaveCount(0);
      await expect(toggle).toContainText('Discord');
      await expect(page.getByTestId('org-discord-input')).toBeVisible();

      await toggle.click();
      await page.getByTestId('org-settings-tab-general').click();
      await expect(drawer).toHaveCount(0);
      await expect(page.getByTestId('org-name-input')).toHaveValue(
        'Unsaved org name',
      );
    });

    test('drawer search jumps to a field; Escape closes only the drawer @cicd', async ({
      page,
    }) => {
      await visitAndWaitForHydration(
        page,
        `/organizations/${data.orgs.features.pk}?settings=general`,
      );
      const toggle = page.getByTestId('org-settings-nav-toggle');
      const drawer = page.getByTestId('org-settings-sidebar');
      await toggle.click();
      await page.getByTestId('org-settings-search').fill('server id');
      await page
        .getByTestId('org-settings-search-hit')
        .filter({
          has: page.locator('span', { hasText: /^Discord Server ID$/ }),
        })
        .click();

      await expect(drawer).toHaveCount(0);
      await expect(toggle).toContainText('Discord');
      await expect(
        page.getByTestId('org-discord-server-id-input'),
      ).toBeFocused();

      await toggle.click();
      await expect(drawer).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(drawer).toHaveCount(0);
      await expect(page.getByTestId('org-settings-modal')).toBeVisible();
    });
  });
});
