import type { Page } from '@playwright/test';

import {
  expect,
  getFirstLeague,
  loginAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  formatReports,
  loadKnownFindings,
  partitionFindings,
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';
import {
  getSignupHistoryData,
  type SignupHistoryData,
} from '../../fixtures/signup-history';

/**
 * User screens swept for rings, outlines and hover/focus growth a clip host cuts: the /users
 * card grid, a profile's tabs, both edit dialogs, the add-user modal with a highlighted site
 * and Discord result, and the event header's HighlightButtons. Read-only; Discord search and
 * the org's linked server and logo are stubbed.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

/** Overlays and the shared player hover card are other areas' sweeps. */
const OVERLAYS =
  '[data-slot=tooltip-content],[data-slot=popover-content],' +
  '[data-slot=select-content],[data-slot=hover-card-content]';
const PAGE_EXCLUDE = `[role=dialog],[role=alertdialog],${OVERLAYS}`;

const ADMIN_PK = 1001;
const PROFILE_TABS = ['overview', 'tournaments', 'leagues', 'games'] as const;
const EDIT_PROFILE_TABS = ['base', 'dota', 'deadlock'] as const;
const SEARCH = 'test';

const DISCORD_RESULTS = [1, 2, 3, 4].map((n) => ({
  user: { id: `90000000000000000${n}`, username: `ring_member_${n}` },
  nick: `Ring Member ${n}`,
  has_site_account: false,
  site_user_pk: null,
}));

async function expectNoClippedRings(
  page: Page,
  vp: Vp,
  name: string,
  root: string,
  exclude: string,
): Promise<void> {
  await expect(page.locator(root)).toHaveCount(1);
  const rings = await sweepRings(page, { root, exclude });
  const reports = [ringOnlyReport(SIZES[vp], rings)];
  const { fresh, matched, stale } = partitionFindings(
    reports,
    `users:${name}`,
    KNOWN,
  );
  expect(
    stale.filter((s) => s.viewport === vp),
    'stale quarantine entries no longer fire; delete them from ' +
      'frontend/tests/playwright/layout-known-findings.json',
  ).toEqual([]);
  expect(fresh, `${name}\n${formatReports(reports, matched)}`).toEqual([]);
}

/** Tags the topmost open dialog as the sweep root. */
async function markDialog(page: Page): Promise<void> {
  const dialog = page
    .locator('[role=dialog]:visible, [role=alertdialog]:visible')
    .last();
  await expect(dialog).toBeVisible();
  await page.waitForLoadState('networkidle');
  await dialog.evaluate((el) => el.setAttribute('data-ring-root', ''));
}

/** The org reads as Discord-linked with a logo, and Discord search answers from a stub. */
async function stubOrgDiscord(page: Page): Promise<void> {
  await page.route('**/api/organizations/*/', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({
      response,
      json: {
        ...body,
        discord_server_id: body.discord_server_id || '1',
        logo: body.logo || '/logo192.png',
      },
    });
  });
  await page.route('**/api/discord/search-discord-members/**', (route) =>
    route.fulfill({ json: { results: DISCORD_RESULTS } }),
  );
}

let orgPk: number;
let signup: SignupHistoryData;

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  const league = await getFirstLeague(ctx);
  if (!league) throw new Error('No leagues. Run: just db::populate::fresh');
  const res = await ctx.request.get(`${API_URL}/leagues/${league.pk}/`);
  expect(res.ok()).toBe(true);
  const detail = (await res.json()) as {
    organization: number | { pk: number };
  };
  orgPk =
    typeof detail.organization === 'object'
      ? detail.organization.pk
      : detail.organization;
  signup = await getSignupHistoryData(ctx);
  await ctx.close();
});

test.describe('users ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const vp of VIEWPORTS) {
    test(`users grid at ${vp} has no clipped rings or outlines`, async ({
      page,
    }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await visitAndWaitForHydration(page, '/users');
      await expect(
        page.locator('[data-testid^="usercard-"]').first(),
      ).toBeVisible({ timeout: 15_000 });
      await expect(
        page.locator('[data-testid="edit-user-btn"]').first(),
      ).toBeVisible();
      await page.waitForLoadState('networkidle');
      await prepareLayoutProbe(page);
      await expectNoClippedRings(
        page,
        vp,
        'grid',
        '#outlet_root',
        PAGE_EXCLUDE,
      );
    });

    test(`user card edit dialog at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await visitAndWaitForHydration(page, '/users');
      await page
        .locator('[data-testid="edit-user-btn"]:visible')
        .first()
        .click();
      await expect(page.getByTestId('edit-user-modal')).toBeVisible();
      await prepareLayoutProbe(page);
      await markDialog(page);
      await expectNoClippedRings(
        page,
        vp,
        'card-edit',
        '[data-ring-root]',
        OVERLAYS,
      );
    });

    for (const tab of PROFILE_TABS) {
      test(`profile ${tab} tab at ${vp}`, async ({ page }) => {
        test.setTimeout(90_000);
        await page.setViewportSize(SIZES[vp]);
        await visitAndWaitForHydration(page, `/user/${ADMIN_PK}?tab=${tab}`);
        await expect(page.getByTestId('user-card-nickname')).toBeVisible({
          timeout: 15_000,
        });
        await expect(
          page.locator('[role=tabpanel][data-state=active]'),
        ).toBeVisible();
        if (tab === 'leagues') {
          await expect(
            page.locator('[data-testid^="mmr-org-block-"]').first(),
          ).toBeVisible();
        }
        await page.waitForLoadState('networkidle');
        await prepareLayoutProbe(page);
        await expectNoClippedRings(
          page,
          vp,
          `profile:${tab}`,
          '#outlet_root',
          PAGE_EXCLUDE,
        );
      });
    }

    for (const tab of EDIT_PROFILE_TABS) {
      test(`edit profile ${tab} tab at ${vp}`, async ({ page }) => {
        test.setTimeout(90_000);
        await page.setViewportSize(SIZES[vp]);
        await visitAndWaitForHydration(page, `/user/${ADMIN_PK}`);
        await page.getByTestId('edit-user-btn').first().click();
        await page.getByTestId(`edit-user-tab-${tab}`).click();
        await expect(page.getByTestId(`edit-user-tab-${tab}`)).toHaveAttribute(
          'data-state',
          'active',
        );
        await expect(
          page.getByTestId(
            tab === 'base' ? 'edit-user-save' : `edit-user-${tab}-save`,
          ),
        ).toBeVisible();
        await prepareLayoutProbe(page);
        await markDialog(page);
        await expectNoClippedRings(
          page,
          vp,
          `edit-profile:${tab}`,
          '[data-ring-root]',
          OVERLAYS,
        );
      });
    }

    for (const column of ['site', 'discord'] as const) {
      test(`add-user modal with a highlighted ${column} result at ${vp}`, async ({
        page,
      }) => {
        test.setTimeout(90_000);
        await page.setViewportSize(SIZES[vp]);
        await stubOrgDiscord(page);
        await visitAndWaitForHydration(
          page,
          `/organizations/${orgPk}?tab=users`,
        );
        await page
          .locator('[data-testid="org-add-member-btn"]:visible')
          .click();
        const modal = page.getByTestId('add-user-modal');
        await expect(modal).toBeVisible();
        const search = modal.getByTestId('add-user-search');
        await search.fill(SEARCH);
        await expect(
          modal.locator('[data-testid^="site-user-result-"]').first(),
        ).toBeVisible({ timeout: 10_000 });
        if (column === 'discord') {
          if (vp === '1440x900') await search.press('Tab');
          else await modal.getByRole('tab', { name: 'Discord' }).click();
          await expect(modal.getByText('Ring Member 1')).toBeVisible();
        }
        await expect(modal.locator('.ring-primary:visible')).toHaveCount(1);
        await prepareLayoutProbe(page);
        await markDialog(page);
        await expectNoClippedRings(
          page,
          vp,
          `add-user:${column}`,
          '[data-ring-root]',
          OVERLAYS,
        );
      });
    }
  }

  test('event header HighlightButtons at 1440x900', async ({ page }) => {
    test.setTimeout(90_000);
    const vp: Vp = '1440x900';
    await page.setViewportSize(SIZES[vp]);
    await stubOrgDiscord(page);
    await visitAndWaitForHydration(page, `/events/${signup.event_pk}`);
    const header = page
      .locator('div.lg\\:flex')
      .filter({ has: page.getByText('Organization', { exact: true }) })
      .last();
    await expect(header.locator('button img')).toBeVisible();
    await page.waitForLoadState('networkidle');
    await header.evaluate((el) => el.setAttribute('data-ring-root', ''));
    await prepareLayoutProbe(page);
    await expectNoClippedRings(
      page,
      vp,
      'event-highlight',
      '[data-ring-root]',
      PAGE_EXCLUDE,
    );
  });
});
