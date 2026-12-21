import type { Locator, Page } from '@playwright/test';
import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  resetOrgNavigation,
  type OrgNavigationData,
} from '../../fixtures/org-navigation';

async function expectFits(page: Page, locator: Locator): Promise<void> {
  await expect(locator).toBeVisible();
  const bounds = await locator.boundingBox();
  expect(bounds).not.toBeNull();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(
    page.viewportSize()!.width,
  );
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
}

test.describe('Organization section navigation @cicd', () => {
  test.describe.configure({ mode: 'serial' });
  let data: OrgNavigationData;
  test.beforeEach(async ({ request, context }) => {
    data = await resetOrgNavigation(request);
    await loginAsUser(context, data.users.admin.pk);
  });

  test('desktop sidebar search opens a matching settings section', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await visitAndWaitForHydration(page, `/organizations/${data.org.pk}`);
    const sidebar = page.getByTestId('org-page-sidebar');
    await expect(sidebar.getByTestId('org-settings-button')).toBeVisible();
    await expect(page.getByTestId('org-page-header')).not.toContainText(
      'Org settings',
    );
    await page.getByTestId('org-section-search-desktop').fill('guild');
    await sidebar.getByTestId('org-settings-nav-discord').click();
    await expect(page.getByTestId('org-settings-modal')).toBeVisible();
    await expect(page).toHaveURL(/settings=discord/);
    await expect(page.getByTestId('org-settings-tab-discord')).toHaveAttribute(
      'data-state',
      'active',
    );
  });

  test('desktop sidebar is full-height at the left page edge', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await visitAndWaitForHydration(page, `/organizations/${data.org.pk}`);
    const sidebar = page.getByTestId('org-page-sidebar');
    await expectFits(page, sidebar);
    const bounds = (await sidebar.boundingBox())!;
    const outlet = (await page.locator('#outlet_root').boundingBox())!;
    expect(bounds.x).toBeLessThanOrEqual(1);
    expect(bounds.y).toBeCloseTo(outlet.y, 0);
    expect(bounds.y + bounds.height).toBeCloseTo(900, 0);
    for (const testId of ['org-header-title', 'org-league-grid']) {
      const content = (await page.getByTestId(testId).boundingBox())!;
      expect(content.x).toBeGreaterThanOrEqual(bounds.x + bounds.width);
    }
    await page.getByTestId('org-tab-users').click();
    await page.setViewportSize({ width: 1440, height: 560 });
    const scrolled = await page
      .locator('#outlet_root [data-slot="scroll-area-viewport"]')
      .evaluate((el) => {
        el.scrollTop = el.scrollHeight;
        return el.scrollTop;
      });
    expect(scrolled).toBeGreaterThan(0);
    const stuck = (await sidebar.boundingBox())!;
    expect(stuck.y).toBeCloseTo(bounds.y, 0);
    expect(stuck.y + stuck.height).toBeCloseTo(560, 0);
    await expectFits(page, sidebar);
  });

  test('desktop search keyboard and no extra fetches', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.org.pk}?tab=events&sentinel=keep`,
    );
    const navigation = page.getByRole('tablist', {
      name: 'Organization sections',
    });
    await expect(navigation).toHaveAttribute('aria-orientation', 'vertical');
    await expect(navigation.getByRole('tab')).toHaveCount(10);
    await expect(page.getByTestId('org-tab-surveys')).toContainText(
      'Survey results',
    );
    await expect(page.getByTestId('org-tab-users')).toContainText(
      `(${data.counts.users})`,
    );
    await expect(page.getByTestId('org-tab-claims-pending-count')).toHaveText(
      String(data.counts.claims_pending),
    );
    await expect(page.getByTestId('org-tab-mmr-requests-count')).toHaveText(
      String(data.counts.mmr_pending),
    );
    for (const track of data.tracks) {
      const value =
        track.value === 'contribution' ? 'contributions' : track.value;
      await expect(page.getByTestId(`org-tab-${value}`)).toContainText(
        track.label,
      );
    }
    const search = page.getByTestId('org-section-search-desktop');
    const requests: string[] = [];
    page.on('request', (request) => {
      if (request.url().includes('/api/') && request.method() === 'GET')
        requests.push(new URL(request.url()).pathname);
    });
    const initialUrl = page.url();
    for (const query of [' MeMBers roster ', 'points', 'unknown-section']) {
      await search.fill(query);
      await expect(page.getByTestId('org-tab-events')).toHaveAttribute(
        'data-retained',
        'true',
      );
      await expect(page).toHaveURL(initialUrl);
      await expect(
        page.getByRole('tabpanel', { name: 'Events', exact: true }),
      ).toBeVisible();
    }
    await search.press('Enter');
    await expect(page).toHaveURL(initialUrl);
    expect(requests).toEqual([]);
    await expect(page.getByTestId('org-section-search-empty')).toContainText(
      'No sections match',
    );
    await search.press('Escape');
    await expect(navigation.getByRole('tab')).toHaveCount(10);
    await search.fill('members');
    await search.press('Enter');
    await expect(page).toHaveURL(/tab=users&sentinel=keep/);
    await search.press('Escape');
    await page.getByTestId('org-tab-events').focus();
    await expect(page.getByTestId('org-tab-events')).toHaveAttribute(
      'aria-selected',
      'true',
    );
    await page.keyboard.press('ArrowDown');
    await expect(page.getByTestId('org-tab-users')).toBeFocused();
    await expect(page.getByTestId('org-tab-users')).toHaveAttribute(
      'aria-selected',
      'true',
    );
  });

  test('phone drawer focus escape selection and hidden sections', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.org.pk}?tab=events`,
    );
    const launcher = page.getByTestId('org-section-launcher');
    await expect(launcher).toContainText(`Events (${data.counts.events})`);
    await expect(page.getByTestId('page-nav-trigger')).toHaveCount(0);
    await launcher.click();
    const search = page.getByTestId('org-section-search-mobile');
    await expect(search).toBeFocused();
    await search.fill('members');
    await search.press('Escape');
    await expect(search).toHaveValue('');
    await expect(page.getByTestId('org-section-drawer')).toBeVisible();
    await search.press('Escape');
    await expect(launcher).toBeFocused();
    await launcher.click();
    await search.fill('members');
    await search.press('Enter');
    await expect(page.getByTestId('org-section-drawer')).toHaveCount(0);
    await expect(launcher).toContainText('Users');
    await launcher.click();
    await expect(search).toHaveValue('');
    for (let index = 0; index < 14; index += 1) {
      await page.keyboard.press('Tab');
      expect(
        await page
          .getByTestId('org-section-drawer')
          .evaluate((el) => el.contains(document.activeElement)),
      ).toBe(true);
    }
    await page.getByTestId('org-section-mobile-users').click();
    await expect(launcher).toBeFocused();
    await expectFits(page, launcher);
  });

  for (const width of [767, 768]) {
    test(`league cards fit the content column at ${width}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await visitAndWaitForHydration(page, `/organizations/${data.org.pk}`);
      const grid = page.getByTestId('org-league-grid');
      await expectFits(page, grid);
      const cards = grid.locator(':scope > a');
      await expect(cards).toHaveCount(data.counts.leagues);
      for (const card of await cards.all()) {
        const bounds = await card.boundingBox();
        for (const item of await card
          .locator('[data-slot="card-title"], [data-slot="badge"]')
          .all()) {
          const inner = await item.boundingBox();
          expect(inner!.x).toBeGreaterThanOrEqual(bounds!.x);
          expect(inner!.x + inner!.width).toBeLessThanOrEqual(
            bounds!.x + bounds!.width,
          );
        }
      }
    });
    test(`users actions fit at md boundary ${width}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await visitAndWaitForHydration(
        page,
        `/organizations/${data.org.pk}?tab=users`,
      );
      const panel = page.getByRole('tabpanel', { name: 'Users', exact: true });
      await expectFits(
        page,
        panel.getByRole('heading', { name: 'Organization Members' }),
      );
      for (const [action, title] of [
        ['org-csv-import-btn', 'Import CSV'],
        ['org-add-member-btn', `Add Member to ${data.org.name}`],
      ] as const) {
        const button = page.getByTestId(action);
        await expectFits(page, button);
        const outer = await panel.boundingBox();
        const inner = await button.boundingBox();
        expect(inner!.x).toBeGreaterThanOrEqual(outer!.x);
        expect(inner!.x + inner!.width).toBeLessThanOrEqual(
          outer!.x + outer!.width,
        );
        await button.focus();
        await page.keyboard.press('Enter');
        await expect(
          page.getByRole('dialog', { name: title, exact: true }),
        ).toBeVisible();
        await page.keyboard.press('Escape');
      }
      const before = await panel.elementHandle();
      await page.setViewportSize({
        width: width === 767 ? 768 : 767,
        height: 900,
      });
      expect(await before!.evaluate((node) => node.isConnected)).toBe(true);
      await expect(page).toHaveURL(/tab=users/);
    });
  }

  test('logout while searching removes restricted results', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.org.pk}?tab=claims`,
    );
    const search = page.getByTestId('org-section-search-desktop');
    await search.fill('review');
    await expect(page.getByTestId('org-tab-claims')).toBeVisible();
    await expect(page.getByTestId('org-tab-mmr-requests')).toBeVisible();
    await page.locator('header [data-testid="user-avatar"]').first().click();
    await page.getByTestId('navbarLogoutButton').click();
    await expect(page.getByTestId('org-tab-claims')).toHaveCount(0);
    await expect(page.getByTestId('org-tab-mmr-requests')).toHaveCount(0);
    await expect(page.getByTestId('org-tab-surveys')).toHaveCount(0);
    await expect(page.getByRole('tabpanel', { name: 'Claims' })).toHaveCount(0);
    await expect(page.getByTestId('org-section-search-empty')).toContainText(
      'No sections match',
    );
    await search.fill('members');
    await expect(page.getByTestId('org-tab-users')).toHaveCount(0);
    await expect(page.getByTestId('org-section-search-empty')).toContainText(
      'No sections match',
    );
  });

  for (const role of ['member', 'outsider'] as const) {
    test(`private organization navigation for ${role}`, async ({
      page,
      context,
    }) => {
      await loginAsUser(context, data.users[role].pk);
      await page.setViewportSize({ width: 390, height: 844 });
      await visitAndWaitForHydration(page, `/organizations/${data.org.pk}`);
      await page.getByTestId('org-section-launcher').click();
      await expect(page.getByTestId('org-section-mobile-claims')).toHaveCount(
        0,
      );
      await expect(
        page.getByTestId('org-section-mobile-mmr-requests'),
      ).toHaveCount(0);
      await expect(
        page.getByTestId('org-section-mobile-promotion'),
      ).toHaveCount(0);
      await expect(page.getByTestId('org-section-mobile-surveys')).toHaveCount(
        0,
      );
      await page.getByTestId('org-section-search-mobile').fill('members');
      await expect(page.getByTestId('org-section-mobile-users')).toHaveCount(0);
      await expect(page.getByTestId('org-section-search-empty')).toContainText(
        'No sections match',
      );
    });
  }
});
