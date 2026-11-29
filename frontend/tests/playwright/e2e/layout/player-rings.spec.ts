import type { BrowserContext, Locator, Page } from '@playwright/test';

import {
  expect,
  loginAdmin,
  loginUserClaimer,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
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
 * Ring audit for the player hover card and the player modal it opens. The route and dialog
 * sweeps skip both: the card is a tooltip and the modal only opens from a player trigger.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

const TRIGGER = '[role=button][aria-label^="View profile for"]';

interface PlayerCase {
  name: string;
  login: (context: BrowserContext) => Promise<void>;
  path: (d: SignupHistoryData) => string;
  /** Visible element that opens the modal on click. */
  opener: (page: Page) => Promise<Locator>;
  /** Hovering the opener shows the player card. */
  hasCard: boolean;
  /** A control the modal must show before it is swept. */
  modalControl: string;
}

async function firstTrigger(page: Page): Promise<Locator> {
  return page.locator(`${TRIGGER}:visible`).first();
}

const CASES: PlayerCase[] = [
  {
    // Admin: edit and view-profile actions in the header.
    name: 'event-signups',
    login: loginAdmin,
    path: (d) => `/events/${d.event_pk}/signups`,
    opener: firstTrigger,
    hasCard: true,
    modalControl: '[data-testid="edit-user-btn"]',
  },
  {
    // League context: the modal and card add league stats.
    name: 'league-matches',
    login: loginAdmin,
    path: () => '/leagues/1/matches',
    opener: firstTrigger,
    hasCard: true,
    modalControl: '[data-testid="edit-user-btn"]',
  },
  {
    // Claimable profile: Dotabuff and Claim Profile share the footer row.
    name: 'claim-profile',
    login: loginUserClaimer,
    path: () => '/users',
    opener: async (page: Page): Promise<Locator> => {
      await page.getByTestId('userSearchInput').fill('Claimable Profile');
      return page
        .locator('[data-testid^="claim-profile-btn-"]:visible')
        .first();
    },
    hasCard: false,
    modalControl: '[data-testid^="claim-profile-modal-btn-"]',
  },
];

let data: SignupHistoryData;

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  data = await getSignupHistoryData(ctx);
  await ctx.close();
});

async function open(page: Page, c: PlayerCase, vp: Vp): Promise<Locator> {
  await page.setViewportSize(SIZES[vp]);
  await visitAndWaitForHydration(page, c.path(data));
  await prepareLayoutProbe(page);
  const opener = await c.opener(page);
  await expect(opener, 'no player trigger on the page').toBeVisible({
    timeout: 15_000,
  });
  return opener;
}

async function audit(
  page: Page,
  root: Locator,
  vp: Vp,
  route: string,
): Promise<void> {
  await page.waitForLoadState('networkidle');
  await root.evaluate((el) => el.setAttribute('data-ring-root', ''));
  const rings = await sweepRings(page, {
    root: '[data-ring-root]',
    exclude: '',
  });
  const reports = [ringOnlyReport(SIZES[vp], rings)];
  const { fresh, matched, stale } = partitionFindings(reports, route, KNOWN);
  expect(
    stale.filter((s) => s.viewport === vp),
    'stale quarantine entries no longer fire; delete them from ' +
      'frontend/tests/playwright/layout-known-findings.json',
  ).toEqual([]);
  expect(fresh, `${route}\n${formatReports(reports, matched)}`).toEqual([]);
}

test.describe('player ring audit (@cicd)', () => {
  for (const c of CASES) {
    for (const vp of VIEWPORTS) {
      test(`player modal from ${c.name} at ${vp} has no clipped rings or outlines`, async ({
        page,
        context,
      }) => {
        test.setTimeout(90_000);
        await c.login(context);
        await (await open(page, c, vp)).click();
        const dialog = page.locator('[role=dialog]:visible').last();
        await expect(dialog).toContainText('Player Profile');
        await expect(dialog.locator(c.modalControl)).toBeVisible();
        await expect(dialog.getByText('Dotabuff')).toBeVisible();
        await audit(page, dialog, vp, `dialog:player-modal:${c.name}`);
      });

      if (!c.hasCard) continue;
      test(`player card from ${c.name} at ${vp} has no clipped rings or outlines`, async ({
        page,
        context,
      }) => {
        test.setTimeout(90_000);
        await c.login(context);
        await (await open(page, c, vp)).hover();
        const card = page.locator('[role=tooltip]:visible', {
          hasText: 'Click for full profile',
        });
        await expect(card).toBeVisible();
        await audit(page, card, vp, `popover:player-card:${c.name}`);
      });
    }
  }
});
