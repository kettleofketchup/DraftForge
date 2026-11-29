import type { BrowserContext, Page } from '@playwright/test';

import {
  expect,
  getTournamentByKey,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';

/**
 * The floating active-draft button is fixed over the main scroll area, so the layout overlap
 * audit skips it. Scrolled to the end of each page, no control may sit under it. Read-only:
 * logs in as a `draft_captain_turn` captain with a pending pick.
 */
test.describe.configure({ retries: 0 });

const WIDTHS = [320, 375, 600, 768, 1024, 1440] as const;
const HEIGHT = 800;
const MATCHES_LEAGUE = 'DTX League';

const FAB = '[data-testid="floating-draft-indicator"]';
const BANNER = '[data-testid="active-draft-banner"]';
const VIEWPORT = '#outlet_root > [data-slot="scroll-area-viewport"]';

interface Covered {
  tag: string;
  text: string;
  hit: string;
}

async function captainWithActiveDraft(ctx: BrowserContext): Promise<number> {
  const tournament = await getTournamentByKey(ctx, 'draft_captain_turn');
  if (!tournament) throw new Error('draft_captain_turn missing');
  for (const { captain: pk } of tournament.teams ?? []) {
    await loginAsUser(ctx, pk);
    const res = await ctx.request.get(`${API_URL}/current_user`);
    const body = (await res.json()) as { active_drafts?: unknown[] };
    if (body.active_drafts?.length) return pk;
  }
  throw new Error('No draft_captain_turn captain has a pending pick');
}

async function leaguePk(ctx: BrowserContext, name: string): Promise<number> {
  const res = await ctx.request.get(`${API_URL}/leagues/`);
  expect(res.ok()).toBe(true);
  const rows = (await res.json()) as { pk: number; name: string }[];
  const row = rows.find((l) => l.name === name);
  if (!row) throw new Error(`${name} missing. Run: just db::populate::fresh`);
  return row.pk;
}

async function scrollToEnd(page: Page): Promise<void> {
  const viewport = page.locator(VIEWPORT);
  await expect
    .poll(
      () =>
        viewport.evaluate((el) => {
          el.scrollTop = el.scrollHeight;
          return el.scrollHeight - el.clientHeight - el.scrollTop;
        }),
      { timeout: 10_000 },
    )
    .toBeLessThanOrEqual(1);
}

/** Controls whose overlap with the button's box hit-tests to the button. */
function coveredControls(page: Page): Promise<Covered[]> {
  return page.evaluate((fabSel) => {
    const fab = document.querySelector<HTMLElement>(fabSel);
    if (!fab) return [];
    const f = fab.getBoundingClientRect();
    const sel = 'button,a[href],input,[role=button],[role=tab]';
    const out: { tag: string; text: string; hit: string }[] = [];
    for (const el of document.querySelectorAll<HTMLElement>(sel)) {
      if (fab.contains(el)) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || style.display === 'none') continue;
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      const left = Math.max(r.left, f.left);
      const right = Math.min(r.right, f.right);
      const top = Math.max(r.top, f.top);
      const bottom = Math.min(r.bottom, f.bottom);
      if (right <= left || bottom <= top) continue;
      const hit = document.elementFromPoint(
        (left + right) / 2,
        (top + bottom) / 2,
      );
      if (hit && fab.contains(hit)) {
        out.push({
          tag: el.tagName.toLowerCase(),
          text: (el.textContent ?? '').trim().slice(0, 40),
          hit: hit.tagName.toLowerCase(),
        });
      }
    }
    return out;
  }, FAB);
}

test.describe('floating draft button covers no controls (@cicd)', () => {
  let captainPk: number;
  let tournamentPk: number;
  let matchesLeaguePk: number;

  test.beforeAll(async ({ browser }) => {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    const tournament = await getTournamentByKey(ctx, 'draft_captain_turn');
    if (!tournament) throw new Error('draft_captain_turn missing');
    tournamentPk = tournament.pk;
    captainPk = await captainWithActiveDraft(ctx);
    matchesLeaguePk = await leaguePk(ctx, MATCHES_LEAGUE);
    await ctx.close();
  });

  const PAGES: { name: string; path: () => string; ready?: string }[] = [
    { name: 'home', path: () => '/' },
    {
      name: 'league matches',
      path: () => `/leagues/${matchesLeaguePk}/matches`,
      ready: 'button:has-text("View Details")',
    },
    { name: 'tournament', path: () => `/tournament/${tournamentPk}` },
    { name: 'events', path: () => '/events' },
  ];

  for (const width of WIDTHS) {
    test(`no control under the button at ${width}px`, async ({
      page,
      context,
    }) => {
      await page.setViewportSize({ width, height: HEIGHT });
      await loginAsUser(context, captainPk);
      const findings: string[] = [];
      for (const p of PAGES) {
        await visitAndWaitForHydration(page, p.path());
        if (p.ready) await expect(page.locator(p.ready).first()).toBeVisible();
        const marker = width < 768 ? FAB : BANNER;
        await expect(page.locator(marker)).toBeVisible({ timeout: 15_000 });
        await scrollToEnd(page);
        for (const c of await coveredControls(page)) {
          findings.push(`${p.name}: <${c.tag}> "${c.text}" (hit ${c.hit})`);
        }
      }
      expect(findings, findings.join('\n')).toEqual([]);
    });
  }
});
