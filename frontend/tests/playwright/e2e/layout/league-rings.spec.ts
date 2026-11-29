import type { BrowserContext, Page } from '@playwright/test';

import {
  expect,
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

/**
 * League page tabs swept for rings, outlines and hover/focus growth a clip host cuts, plus the
 * win-rate histogram (league-stats) with a highlighted bar in the player panel. Read-only: the
 * leagues are looked up by name, and the matches league must hold a radiant- and a dire-won card.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

/** Overlays and the shared player/team hover card are other areas' sweeps. */
const OVERLAYS =
  '[data-slot=tooltip-content],[data-slot=popover-content],' +
  '[data-slot=select-content],[data-slot=hover-card-content]';
const EXCLUDE = `[role=dialog],[role=alertdialog],${OVERLAYS}`;

const MATCHES_LEAGUE = 'DTX League';
const STATS_LEAGUE = 'Strip Stats League';
const STATS_PLAYER = 'strip_ace';

const TABS = [
  'info',
  'tournaments',
  'users',
  'matches',
  'mmr-requests',
  'lobby-bots',
] as const;
type Tab = (typeof TABS)[number];

interface LeagueRow {
  pk: number;
  name: string;
}

async function leaguePk(ctx: BrowserContext, name: string): Promise<number> {
  const res = await ctx.request.get(`${API_URL}/leagues/`);
  expect(res.ok()).toBe(true);
  const row = ((await res.json()) as LeagueRow[]).find((l) => l.name === name);
  if (!row) throw new Error(`${name} missing. Run: just db::populate::fresh`);
  return row.pk;
}

async function expectNoClippedRings(
  page: Page,
  vp: Vp,
  name: string,
  root: string,
  exclude: string = EXCLUDE,
): Promise<void> {
  await expect(page.locator(root)).toHaveCount(1);
  const rings = await sweepRings(page, { root, exclude });
  const reports = [ringOnlyReport(SIZES[vp], rings)];
  const { fresh, matched, stale } = partitionFindings(
    reports,
    `league:${name}`,
    KNOWN,
  );
  expect(
    stale.filter((s) => s.viewport === vp),
    'stale quarantine entries no longer fire; delete them from ' +
      'frontend/tests/playwright/layout-known-findings.json',
  ).toEqual([]);
  expect(fresh, `${name}\n${formatReports(reports, matched)}`).toEqual([]);
}

let matchesPk: number;
let statsPk: number;

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  matchesPk = await leaguePk(ctx, MATCHES_LEAGUE);
  statsPk = await leaguePk(ctx, STATS_LEAGUE);
  await ctx.close();
});

async function waitForTab(page: Page, tab: Tab): Promise<void> {
  const panel = page.locator('[role=tabpanel][data-state=active]');
  await expect(panel).toBeVisible();
  if (tab === 'matches') {
    await expect(page.locator('[data-winner=radiant]').first()).toBeVisible();
    await expect(page.locator('[data-winner=dire]').first()).toBeVisible();
  }
  if (tab === 'users') {
    await expect(
      panel.locator('[data-testid^="usercard-"]').first(),
    ).toBeVisible();
  }
  await page.waitForLoadState('networkidle');
}

test.describe('league ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const vp of VIEWPORTS) {
    for (const tab of TABS) {
      test(`${tab} tab at ${vp} has no clipped rings or outlines`, async ({
        page,
      }) => {
        test.setTimeout(90_000);
        await page.setViewportSize(SIZES[vp]);
        await visitAndWaitForHydration(page, `/leagues/${matchesPk}/${tab}`);
        await waitForTab(page, tab);
        await prepareLayoutProbe(page);
        await expectNoClippedRings(
          page,
          vp,
          `tab:${tab}`,
          '[data-testid="league-page"]',
        );
      });
    }

    test(`win-rate histogram with a highlighted bar at ${vp}`, async ({
      page,
    }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await visitAndWaitForHydration(page, `/leagues/${statsPk}/users`);
      await page
        .getByTestId(`usercard-${STATS_PLAYER}`)
        .locator('button:has(svg.lucide-eye)')
        .click();
      const summary = page.getByTestId('player-league-summary');
      await expect(
        summary
          .getByTestId('win-rate-histogram')
          .locator('[data-highlighted="true"]'),
      ).toHaveCount(1);
      await page.waitForLoadState('networkidle');
      await prepareLayoutProbe(page);
      await expectNoClippedRings(
        page,
        vp,
        'player-summary',
        '[data-testid="player-league-summary"]',
        OVERLAYS,
      );
    });
  }
});

interface Overflow {
  testid: string;
  pastEdgePx: number;
}

test.describe('league matches fit the viewport (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const vp of VIEWPORTS) {
    test(`match cards at ${vp} stay inside the card and the viewport`, async ({
      page,
    }) => {
      test.setTimeout(60_000);
      await page.setViewportSize(SIZES[vp]);
      await visitAndWaitForHydration(page, `/leagues/${matchesPk}/matches`);
      await waitForTab(page, 'matches');

      const overflows = await page.evaluate((): Overflow[] => {
        const limit = document.documentElement.clientWidth;
        const cards = document.querySelectorAll<HTMLElement>(
          '[data-testid^="league-match-card-"]',
        );
        return [...cards].flatMap((card) => {
          const edge = Math.min(card.getBoundingClientRect().right, limit);
          let right = card.getBoundingClientRect().right;
          card.querySelectorAll('*').forEach((el) => {
            right = Math.max(right, el.getBoundingClientRect().right);
          });
          const past = right - edge;
          return past > 0.5
            ? [
                {
                  testid: card.dataset.testid ?? '',
                  pastEdgePx: Math.round(past),
                },
              ]
            : [];
        });
      });
      expect(overflows, 'match card content past the card or viewport').toEqual(
        [],
      );
      expect(
        await page.evaluate(
          () =>
            document.documentElement.scrollWidth -
            document.documentElement.clientWidth,
        ),
        'document scrolls sideways',
      ).toBeLessThanOrEqual(0);
    });
  }
});
