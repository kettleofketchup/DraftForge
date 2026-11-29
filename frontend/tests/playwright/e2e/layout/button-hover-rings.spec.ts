import type { Locator, Page } from '@playwright/test';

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
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';
import {
  getSignupHistoryData,
  type SignupHistoryData,
} from '../../fixtures/signup-history';

/**
 * The shared <Button> must not grow past its layout box on hover: a full-width button flush
 * with a dialog's scroll viewport would lose its sides to the clip. Two known cases are opened
 * and swept for hover findings, and the button's hovered box is compared with its resting box.
 */
test.describe.configure({ retries: 0 });

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

const PLAYER_TRIGGER = '[role=button][aria-label^="View profile for"]';

const DISCORD_RESULTS = [1, 2, 3].map((n) => ({
  user: { id: `90000000000000001${n}`, username: `hover_member_${n}` },
  nick: `Hover Member ${n}`,
  has_site_account: false,
  site_user_pk: null,
}));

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

/** The org reads as Discord-linked, so the add-user modal shows its Discord column. */
async function stubOrgDiscord(page: Page): Promise<void> {
  await page.route('**/api/organizations/*/', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({
      response,
      json: { ...body, discord_server_id: body.discord_server_id || '1' },
    });
  });
  await page.route('**/api/discord/search-discord-members/**', (route) =>
    route.fulfill({ json: { results: DISCORD_RESULTS } }),
  );
}

async function markDialog(page: Page): Promise<Locator> {
  const dialog = page.locator('[role=dialog]:visible').last();
  await expect(dialog).toBeVisible();
  await page.waitForLoadState('networkidle');
  await dialog.evaluate((el) => el.setAttribute('data-ring-root', ''));
  return dialog;
}

async function expectNoHoverGrowth(
  page: Page,
  vp: Vp,
  name: string,
  button: Locator,
): Promise<void> {
  await expect(button).toBeVisible();
  const rings = await sweepRings(page, {
    root: '[data-ring-root]',
    exclude: '',
  });
  const hover = rings.filter((r) => r.state === 'hover');
  expect(
    hover,
    `${name}\n${formatReports([ringOnlyReport(SIZES[vp], rings)])}`,
  ).toEqual([]);

  const rest = await button.boundingBox();
  await button.hover();
  const hovered = await button.boundingBox();
  expect(rest, 'button has no box at rest').not.toBeNull();
  expect(hovered!.width, `${name}: hover widened the button`).toBeCloseTo(
    rest!.width,
    0,
  );
  expect(hovered!.height, `${name}: hover heightened the button`).toBeCloseTo(
    rest!.height,
    0,
  );
}

test.describe('button hover ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const vp of VIEWPORTS) {
    test(`player modal Dotabuff button at ${vp} keeps its box on hover`, async ({
      page,
    }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await visitAndWaitForHydration(
        page,
        `/events/${signup.event_pk}/signups`,
      );
      await prepareLayoutProbe(page);
      const trigger = page.locator(`${PLAYER_TRIGGER}:visible`).first();
      await expect(trigger, 'no player trigger on the page').toBeVisible({
        timeout: 15_000,
      });
      await trigger.click();
      const dialog = await markDialog(page);
      await expect(dialog).toContainText('Player Profile');
      await expectNoHoverGrowth(
        page,
        vp,
        'player-modal',
        dialog.getByRole('link', { name: 'Dotabuff' }),
      );
    });

    test(`add-user modal Refresh Discord Members at ${vp} keeps its box on hover`, async ({
      page,
    }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await stubOrgDiscord(page);
      await visitAndWaitForHydration(page, `/organizations/${orgPk}?tab=users`);
      await page.locator('[data-testid="org-add-member-btn"]:visible').click();
      const modal = page.getByTestId('add-user-modal');
      await expect(modal).toBeVisible();
      await modal.getByTestId('add-user-search').fill('test');
      if (vp === '375x667')
        await modal.getByRole('tab', { name: 'Discord' }).click();
      await expect(modal.getByText('Hover Member 1')).toBeVisible({
        timeout: 10_000,
      });
      await prepareLayoutProbe(page);
      await markDialog(page);
      await expectNoHoverGrowth(
        page,
        vp,
        'add-user-discord',
        modal.getByRole('button', { name: 'Refresh Discord Members' }),
      );
    });
  }
});
