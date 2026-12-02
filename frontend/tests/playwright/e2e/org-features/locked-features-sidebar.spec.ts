import {
  expect,
  loginAdmin,
  loginOrgFeatures,
  resetOrgFeatures,
  test,
  visitAndWaitForHydration,
  type OrgFeaturesTestData,
} from '../../fixtures';

test.describe('Org features: locked features sidebar @cicd', () => {
  let data: OrgFeaturesTestData;

  test.beforeEach(async ({ request }) => {
    data = await resetOrgFeatures(request);
  });

  test('site admin finds, unlocks and relocks a feature from site administration @cicd', async ({
    page,
    context,
  }) => {
    await loginAdmin(context);
    const pk = data.orgs.locked.pk;
    await page.setViewportSize({ width: 1440, height: 900 });
    await visitAndWaitForHydration(page, `/organizations/${pk}`);
    await expect(page.getByTestId('locked-features-panel')).toHaveCount(0);

    const search = page.getByTestId('org-section-search-desktop');
    await search.fill('unlock');
    await expect(page.getByTestId('org-tab-locked-features')).toContainText(
      'Locked features',
    );
    await expect(page.getByTestId('org-page-sidebar')).toContainText(
      'Site administration',
    );
    await search.press('Enter');
    await expect(page).toHaveURL(/tab=locked-features/);
    const panel = page.getByRole('tabpanel', { name: 'Locked features' });
    await expect(panel.getByTestId('locked-features-panel')).toBeVisible();

    const toggle = page.getByTestId('locked-feature-switch-promotion');
    await expect(toggle).toHaveAttribute('aria-checked', 'false');
    await toggle.click();
    const notes = page.getByTestId('locked-feature-notes-promotion');
    await notes.fill('Synthetic trial note retained while locked');
    const unlocked = page.waitForResponse(
      (resp) =>
        resp.request().method() === 'PUT' &&
        resp.url().includes(`/organizations/${pk}/features/`),
    );
    await page.getByTestId('locked-feature-save-promotion').click();
    expect((await unlocked).status()).toBe(200);

    await page.reload();
    await expect(page.getByTestId('org-tab-promotion')).toBeVisible();
    const reloaded = page.getByTestId('locked-feature-switch-promotion');
    await expect(reloaded).toHaveAttribute('aria-checked', 'true');
    await reloaded.click();
    const relocked = page.waitForResponse(
      (resp) =>
        resp.request().method() === 'PUT' &&
        resp.url().includes(`/organizations/${pk}/features/`),
    );
    await page.getByTestId('locked-feature-save-promotion').click();
    expect((await relocked).status()).toBe(200);
    await page.reload();
    await expect(
      page.getByTestId('locked-feature-switch-promotion'),
    ).toHaveAttribute('aria-checked', 'false');
    await expect(page.getByTestId('org-tab-promotion')).toHaveCount(0);
    await expect(
      page.getByTestId('locked-feature-notes-promotion'),
    ).toHaveValue('Synthetic trial note retained while locked');
  });

  test('site admin opens locked features from the phone drawer @cicd', async ({
    page,
    context,
  }) => {
    await loginAdmin(context);
    await page.setViewportSize({ width: 390, height: 844 });
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.orgs.locked.pk}`,
    );
    await page.getByTestId('org-section-launcher').click();
    await expect(page.getByTestId('org-section-drawer')).toContainText(
      'Site administration',
    );
    await page.getByTestId('org-section-mobile-locked-features').click();
    await expect(page.getByTestId('locked-features-panel')).toBeVisible();
  });

  for (const role of ['admin', 'staff', 'member', 'outsider'] as const) {
    test(`org ${role} never sees locked features, even from a direct link @cicd`, async ({
      page,
      context,
    }) => {
      await loginOrgFeatures(context, role);
      const pk = data.orgs.features.pk;
      const featureRequests: string[] = [];
      page.on('request', (request) => {
        if (request.url().includes(`/organizations/${pk}/features/`))
          featureRequests.push(request.url());
      });
      await page.setViewportSize({ width: 1440, height: 900 });
      await visitAndWaitForHydration(
        page,
        `/organizations/${pk}?tab=locked-features`,
      );
      await expect(page).not.toHaveURL(/tab=locked-features/);
      await expect(
        page.getByRole('tabpanel', { name: 'Leagues', exact: true }),
      ).toBeVisible();
      await expect(page.getByTestId('org-tab-locked-features')).toHaveCount(0);
      await expect(page.getByTestId('locked-features-panel')).toHaveCount(0);
      await page.getByTestId('org-section-search-desktop').fill('locked');
      await expect(page.getByTestId('org-section-search-empty')).toBeVisible();
      await page.setViewportSize({ width: 390, height: 844 });
      await page.getByTestId('org-section-launcher').click();
      await expect(
        page.getByTestId('org-section-mobile-locked-features'),
      ).toHaveCount(0);
      expect(featureRequests).toEqual([]);
    });
  }
});
