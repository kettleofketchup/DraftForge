import type { Locator, Page } from '@playwright/test';

import {
  expect,
  getFirstLeague,
  getTournamentByKey,
  loginAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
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
import { TournamentPage } from '../../helpers/tournament';

/**
 * The shared hover card (SharedPopoverRenderer) is opened from each consumer and must sit
 * wholly inside the viewport, with nothing inside it clipped, on a phone and on desktop.
 */
test.describe.configure({ retries: 0 });

const VIEWPORTS = [
  { width: 375, height: 667 },
  { width: 1440, height: 900 },
];

interface HoverCase {
  name: string;
  /** Navigates to the page (and opens any dialog) holding the trigger. */
  open: (page: Page) => Promise<void>;
  /** CSS selector for the hover trigger; the first visible match is hovered. */
  trigger: string;
  /** Card width on desktop. */
  desktopWidth: number;
}

let signups: SignupHistoryData;
let leaguePk: number;
let draftTournamentPk: number;

async function visit(page: Page, path: string): Promise<void> {
  await visitAndWaitForHydration(page, path);
  await prepareLayoutProbe(page);
}

const CASES: HoverCase[] = [
  {
    name: 'event signup row',
    open: (page) => visit(page, `/events/${signups.event_pk}/signups`),
    trigger:
      '[data-testid^="event-signup-row-"] [role=button][aria-label^="View profile for"]',
    desktopWidth: 400,
  },
  {
    name: 'league match row',
    open: (page) => visit(page, `/leagues/${leaguePk}/matches`),
    trigger:
      '[data-testid^="league-match-card-"] [role=button][aria-label^="View profile for"]',
    desktopWidth: 400,
  },
  {
    name: 'team draft pick order',
    open: async (page) => {
      await visit(page, `/tournament/${draftTournamentPk}/teams`);
      const tournamentPage = new TournamentPage(page);
      await tournamentPage.clickStartDraft();
      await tournamentPage.waitForDraftModal();
    },
    trigger: '[role=dialog] [role=button][aria-label$=" roster"]',
    desktopWidth: 640,
  },
];

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  signups = await getSignupHistoryData(ctx);
  const league = await getFirstLeague(ctx);
  if (!league) throw new Error('no league seeded; run just db::populate::all');
  leaguePk = league.pk;
  const tournament = await getTournamentByKey(ctx, 'strip_stats');
  if (!tournament) throw new Error('strip_stats tournament missing');
  draftTournamentPk = tournament.pk;
  await ctx.close();
});

async function openHoverCard(page: Page, trigger: string): Promise<Locator> {
  const target = page.locator(`${trigger}:visible`).first();
  await expect(target).toBeVisible({ timeout: 30_000 });
  await target.scrollIntoViewIfNeeded();
  await target.hover();
  const card = page.getByRole('tooltip');
  await expect(card).toBeVisible();
  await page.waitForLoadState('networkidle');
  await card.evaluate((el) => el.setAttribute('data-ring-root', ''));
  return card;
}

test.describe('shared hover card viewport fit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const c of CASES) {
    for (const vp of VIEWPORTS) {
      test(`${c.name} card at ${vp.width}x${vp.height} stays inside the viewport`, async ({
        page,
      }) => {
        test.setTimeout(90_000);
        await page.setViewportSize(vp);
        await c.open(page);
        const card = await openHoverCard(page, c.trigger);

        const box = await card.boundingBox();
        if (!box) throw new Error('hover card has no bounding box');
        const where = `card x=${box.x} y=${box.y} w=${box.width} h=${box.height}`;
        expect(box.x, where).toBeGreaterThanOrEqual(0);
        expect(box.y, where).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width, where).toBeLessThanOrEqual(vp.width);
        expect(box.y + box.height, where).toBeLessThanOrEqual(vp.height);
        if (vp.width >= 1024) expect(box.width, where).toBe(c.desktopWidth);
        const spill = await card.evaluate(
          (el) => el.scrollWidth - el.clientWidth,
        );
        expect(spill, `card content is ${spill}px wider than the card`).toBe(0);

        const rings = await sweepRings(page, {
          root: '[data-ring-root]',
          exclude: '',
        });
        expect(rings, formatReports([ringOnlyReport(vp, rings)])).toEqual([]);
      });
    }
  }
});
