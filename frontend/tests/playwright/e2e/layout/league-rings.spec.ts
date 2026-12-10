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
/**
 * Long captain nicknames that wrap ("Auth Matrix Org Member"). Found by organisation: the league
 * edit spec renames the first league, which is this one.
 */
const LONG_NAMES_ORG = 'Auth Matrix Test Org';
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
  organization_name: string | null;
}

async function leaguePk(
  ctx: BrowserContext,
  name: string,
  by: 'name' | 'organization_name' = 'name',
): Promise<number> {
  const res = await ctx.request.get(`${API_URL}/leagues/`);
  expect(res.ok()).toBe(true);
  const row = ((await res.json()) as LeagueRow[]).find((l) => l[by] === name);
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
let longNamesPk: number;
let statsPk: number;

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  matchesPk = await leaguePk(ctx, MATCHES_LEAGUE);
  longNamesPk = await leaguePk(ctx, LONG_NAMES_ORG, 'organization_name');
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

/** 1024-1279 is the two-column grid, where each card is ~470-600px wide. */
const FIT_WIDTHS = [320, 375, 480, 600, 768, 1024, 1100, 1280, 1440, 1920];

interface Spill {
  card: string;
  el: string;
  /** Painted px past the card's border box, per side. */
  l: number;
  r: number;
  t: number;
  b: number;
}

/** Every descendant's border box plus hard ring/outline paint, outside its card's border box. */
function cardSpills(): Spill[] {
  const extent = (cs: CSSStyleDeclaration) => {
    const e = { l: 0, r: 0, t: 0, b: 0 };
    const grow = (n: number, x = 0, y = 0) => {
      e.l = Math.max(e.l, n - x);
      e.r = Math.max(e.r, n + x);
      e.t = Math.max(e.t, n - y);
      e.b = Math.max(e.b, n + y);
    };
    let depth = 0;
    let cur = '';
    const layers: string[] = [];
    for (const ch of cs.boxShadow === 'none' ? '' : cs.boxShadow) {
      if (ch === '(') depth += 1;
      if (ch === ')') depth -= 1;
      if (ch === ',' && depth === 0) {
        layers.push(cur);
        cur = '';
      } else cur += ch;
    }
    if (cur) layers.push(cur);
    for (const layer of layers) {
      if (/\binset\b/.test(layer) || /\btransparent\b/.test(layer)) continue;
      const alpha = layer.match(/\/\s*([\d.]+)(%?)\)/);
      if (alpha && parseFloat(alpha[1]) / (alpha[2] ? 100 : 1) < 0.15) continue;
      const [x = 0, y = 0, blur = 0, spread = 0] = (
        layer.replace(/[a-z]+\([^)]*\)/g, '').match(/-?[\d.]+px/g) ?? []
      ).map(parseFloat);
      if (blur === 0 && spread > 0) grow(spread, x, y);
    }
    const ow = parseFloat(cs.outlineWidth) || 0;
    if (cs.outlineStyle !== 'none' && ow > 0)
      grow(ow + (parseFloat(cs.outlineOffset) || 0));
    return e;
  };
  const describe = (el: Element) => {
    const w = el.getAttribute('data-winner');
    const cls = (el.getAttribute('class') ?? '').split(/\s+/).slice(0, 6);
    return `${el.tagName.toLowerCase()}${w ? `[data-winner=${w}]` : ''} .${cls.join('.')}`;
  };
  const cards = document.querySelectorAll<HTMLElement>(
    '[data-testid^="league-match-card-"]',
  );
  return [...cards].flatMap((card) => {
    const c = card.getBoundingClientRect();
    const out: Spill[] = [];
    card.querySelectorAll('*').forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) return;
      const cs = getComputedStyle(el);
      if (
        cs.visibility === 'hidden' ||
        (cs.position === 'absolute' && r.width <= 1)
      )
        return;
      const e = extent(cs);
      const s = {
        l: c.left - (r.left - e.l),
        r: r.right + e.r - c.right,
        t: c.top - (r.top - e.t),
        b: r.bottom + e.b - c.bottom,
      };
      if (Math.max(s.l, s.r, s.t, s.b) > 0.5)
        out.push({
          card: card.dataset.testid ?? '',
          el: describe(el),
          l: Math.round(s.l),
          r: Math.round(s.r),
          t: Math.round(s.t),
          b: Math.round(s.b),
        });
    });
    return out;
  });
}

/** Cards whose header sits more than one content inset below the card's top edge. */
function headerBands(): string[] {
  return [
    ...document.querySelectorAll<HTMLElement>(
      '[data-testid^="league-match-card-"]',
    ),
  ].flatMap((card) => {
    const header = card.querySelector('svg.lucide-trophy');
    if (!header) return [`${card.dataset.testid}: no header`];
    const gap =
      header.getBoundingClientRect().top - card.getBoundingClientRect().top;
    return gap > 24 ? [`${card.dataset.testid}: ${Math.round(gap)}px`] : [];
  });
}

/** Captain names squeezed to under four letters per line on average. */
function squeezedNames(): string[] {
  return [...document.querySelectorAll<HTMLElement>('[data-captain-name]')]
    .filter((p) => {
      const text = (p.textContent ?? '').replace(/\s+/g, '');
      const lh = parseFloat(getComputedStyle(p).lineHeight);
      const lines = Math.round(p.getBoundingClientRect().height / lh);
      return lines > 1 && text.length / lines < 4;
    })
    .map((p) => p.textContent ?? '');
}

test.describe('league match cards fit at every width (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const [league, pk] of [
    [MATCHES_LEAGUE, () => matchesPk],
    [LONG_NAMES_ORG, () => longNamesPk],
  ] as const) {
    for (const width of FIT_WIDTHS) {
      test(`${league} match cards stay inside the card at ${width}px`, async ({
        page,
      }) => {
        test.setTimeout(60_000);
        await page.setViewportSize({ width, height: 900 });
        await visitAndWaitForHydration(page, `/leagues/${pk()}/matches`);
        await waitForTab(page, 'matches');

        expect(
          await page.evaluate(cardSpills),
          'match card content painted past the card border',
        ).toEqual([]);
        expect(
          await page.evaluate(headerBands),
          'empty band above the match card header',
        ).toEqual([]);
        expect(
          await page.evaluate(squeezedNames),
          'captain names squeezed to a few letters per line',
        ).toEqual([]);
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
  }
});
