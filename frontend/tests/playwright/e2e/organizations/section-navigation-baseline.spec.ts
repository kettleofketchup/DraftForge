import { mkdir } from 'node:fs/promises';
import path from 'node:path';

import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  getOrgNavigationData,
  resetOrgNavigation,
} from '../../fixtures/org-navigation';

const captureDir = path.resolve('test-results/org-navigation/after');

test('synthetic organization and settings navigation after captures', async ({
  page,
  context,
  request,
}, testInfo) => {
  await mkdir(captureDir, { recursive: true });
  const data = await resetOrgNavigation(request);
  expect(await getOrgNavigationData(request)).toEqual(data);
  await loginAsUser(context, data.users.admin.pk);

  for (const [name, viewport] of [
    ['desktop', { width: 1440, height: 900 }],
    ['phone', { width: 390, height: 844 }],
  ] as const) {
    await page.setViewportSize(viewport);
    await visitAndWaitForHydration(page, `/organizations/${data.org.pk}`);
    if (name === 'desktop') {
      await expect(page.getByTestId('org-settings-button')).toBeVisible();
      await expect(page.getByTestId('org-tab-mmr-requests')).toHaveCount(1);
    } else {
      await expect(page.getByTestId('org-section-launcher')).toBeVisible();
    }
    await page.evaluate(() => document.fonts.ready);
    await page.screenshot({
      path: path.join(captureDir, `organization-${name}.png`),
      fullPage: true,
    });

    const bounds = await page.evaluate(() => ({
      viewport: window.innerWidth,
      documentWidth: document.documentElement.scrollWidth,
      tabs: Array.from(
        document.querySelectorAll('[data-testid^="org-tab-"]'),
      ).map((node) => {
        const rect = node.getBoundingClientRect();
        return {
          id: node.getAttribute('data-testid'),
          left: rect.left,
          right: rect.right,
          width: rect.width,
        };
      }),
    }));
    await testInfo.attach(`after-bounds-${name}`, {
      body: JSON.stringify(bounds, null, 2),
      contentType: 'application/json',
    });

    if (name === 'phone')
      await page.getByTestId('org-section-launcher').click();
    await page.getByTestId('org-settings-button').click();
    await expect(page.getByTestId('org-settings-modal')).toBeVisible();
    if (name === 'phone')
      await page.getByTestId('org-settings-nav-toggle').click();
    await expect(page.getByTestId('org-settings-tab-general')).toHaveAttribute(
      'data-state',
      'active',
    );
    await page.screenshot({
      path: path.join(captureDir, `settings-${name}.png`),
      fullPage: true,
    });
  }
});
