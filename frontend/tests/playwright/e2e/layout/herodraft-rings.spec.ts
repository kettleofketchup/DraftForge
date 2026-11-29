import type { Browser, BrowserContext, Locator, Page } from '@playwright/test';

import { expect, loginAsUser, test } from '../../fixtures';
import { API_URL, BASE_URL } from '../../fixtures/base-url';
import { postWithCsrf } from '../../fixtures/events';
import {
  formatReports,
  loadKnownFindings,
  partitionFindings,
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';
import { HeroDraftPage } from '../../helpers/HeroDraftPage';

/**
 * The hero draft screen in its main states, swept for rings, outlines and hover/focus growth
 * a clip container cuts: drafting (banned, suggested, search-matched and selected heroes, chat)
 * and the completed draft. Runs on the shared drafting_phase draft, which the fetch resets;
 * the file name also matches the herodraft project, so it runs only in the layout project.
 */
test.describe.configure({ mode: 'serial', retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};

/** Tooltips and menus layer by design. */
const OVERLAYS =
  '[data-slot=tooltip-content],[data-slot=popover-content],' +
  '[data-slot=select-content],[data-slot=hover-card-content],[role=menu]';
/** The draft screen is itself a full-screen dialog; only the dialogs over it are skipped. */
const ALL_OVERLAYS =
  '[role=dialog]:not([data-testid="herodraft-modal"]),[role=alertdialog],' +
  OVERLAYS;

interface DraftTeamInfo {
  id: number;
  captain: { pk: number };
  is_first_pick: boolean | null;
}

interface DraftInfo {
  pk: number;
  state: string;
  current_round: number | null;
  rounds: Array<{ draft_team: number; action_type: 'pick' | 'ban' }>;
  draft_teams: DraftTeamInfo[];
}

interface Captain {
  teamId: number;
  context: BrowserContext;
  page: Page;
}

async function fetchJson<T>(context: BrowserContext, url: string): Promise<T> {
  const res = await context.request.get(url, { timeout: 15_000 });
  expect(res.ok(), `${url}: ${res.status()}`).toBe(true);
  return (await res.json()) as T;
}

async function openCaptain(
  browser: Browser,
  draftPk: number,
  team: DraftTeamInfo,
): Promise<Captain> {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    viewport: SIZES['1440x900'],
  });
  await loginAsUser(context, team.captain.pk);
  const page = await context.newPage();
  await page.goto(`${BASE_URL}/herodraft/${draftPk}`);
  const draftPage = new HeroDraftPage(page);
  await draftPage.waitForModal();
  await draftPage.waitForConnection(20_000);
  return { teamId: team.id, context, page };
}

/** Waits for the server to drop both captains; a late disconnect would pause the next spec's draft. */
async function waitForDisconnect(
  browser: Browser,
  draftPk: number,
): Promise<void> {
  const probe = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    await expect
      .poll(
        async () =>
          (
            await fetchJson<{ draft_teams: Array<{ is_connected: boolean }> }>(
              probe,
              `${API_URL}/herodraft/${draftPk}/`,
            )
          ).draft_teams.some((t) => t.is_connected),
        { timeout: 15_000 },
      )
      .toBe(false);
  } finally {
    await probe.close();
  }
}

function heroButtons(page: Page, attr: string): Locator {
  return page.locator(
    `[data-testid="herodraft-attr-grid-${attr}"] [data-testid^="herodraft-hero-"][data-hero-id]`,
  );
}

async function suggest(
  page: Page,
  hero: Locator,
  action: 'pick' | 'ban',
): Promise<void> {
  await hero.click({ button: 'right' });
  const menu = page.getByTestId('herodraft-hero-suggest-menu');
  await expect(menu).toBeVisible();
  await page.getByTestId(`herodraft-hero-suggest-${action}`).click();
  await expect(menu).toBeHidden();
}

async function sendChat(page: Page, text: string): Promise<void> {
  const input = page.getByTestId('herodraft-chat-input');
  await expect(input).toBeEnabled({ timeout: 15_000 });
  await input.fill(text);
  // Chat allows 8 messages per 10s, suggestions included; a rate-limited send keeps its text.
  await expect(async () => {
    await input.press('Enter');
    await expect(input).toHaveValue('', { timeout: 1_000 });
  }).toPass({ intervals: [1_000], timeout: 30_000 });
}

/** Sweeps `root` (default: the draft screen) and checks it against the quarantine as `herodraft:<name>`. */
async function sweep(
  page: Page,
  vp: Vp,
  name: string,
  root: Locator | null = null,
): Promise<void> {
  await page.setViewportSize(SIZES[vp]);
  let rootSel = '[data-testid="herodraft-modal"]';
  let exclude = ALL_OVERLAYS;
  if (root) {
    await page.evaluate(() =>
      document
        .querySelectorAll('[data-ring-root]')
        .forEach((el) => el.removeAttribute('data-ring-root')),
    );
    await root.evaluate((el) => el.setAttribute('data-ring-root', ''));
    rootSel = '[data-ring-root]';
    exclude = OVERLAYS;
  }
  const rings = await sweepRings(page, { root: rootSel, exclude });
  const reports = [ringOnlyReport(SIZES[vp], rings)];
  const { fresh, matched, stale } = partitionFindings(
    reports,
    `herodraft:${name}`,
    KNOWN,
  );
  expect
    .soft(
      stale.filter((s) => s.viewport === vp),
      'stale quarantine entries no longer fire; delete them from ' +
        'frontend/tests/playwright/layout-known-findings.json',
    )
    .toEqual([]);
  expect
    .soft(fresh, `herodraft:${name}\n${formatReports(reports, matched)}`)
    .toEqual([]);
}

test.describe('hero draft ring audit (@cicd)', () => {
  let draft: DraftInfo;
  let captains: Captain[] = [];

  test.beforeEach(async ({ browser }) => {
    test.skip(
      test.info().project.name !== 'layout',
      'a layout sweep; the herodraft project also matches this file name',
    );
    const setup = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      draft = await fetchJson<DraftInfo>(
        setup,
        `${API_URL}/tests/herodraft-by-key/drafting_phase/`,
      );
    } finally {
      await setup.close();
    }
    // Both captains connect, or the tick loop pauses the draft.
    captains = [];
    for (const team of draft.draft_teams) {
      captains.push(await openCaptain(browser, draft.pk, team));
    }
  });

  test.afterEach(async ({ browser }) => {
    for (const c of captains) await c.context.close().catch(() => {});
    captains = [];
    if (draft) await waitForDisconnect(browser, draft.pk);
  });

  /** The captain whose turn it is, after the first ban has gone in. */
  async function banFirstHeroAndGetActive(): Promise<Captain> {
    const first = captains.find((c) => c.teamId === draft.rounds[0].draft_team);
    if (!first) throw new Error('no captain owns round 1');
    const banned = await heroButtons(first.page, 'str')
      .nth(1)
      .getAttribute('data-hero-id');
    const res = await postWithCsrf(
      first.context,
      `${API_URL}/herodraft/${draft.pk}/submit-pick/`,
      { hero_id: Number(banned) },
    );
    expect(res.ok(), await res.text()).toBe(true);
    const now = await fetchJson<DraftInfo>(
      first.context,
      `${API_URL}/herodraft/${draft.pk}/`,
    );
    const owner = now.rounds[now.current_round ?? 0].draft_team;
    const active = captains.find((c) => c.teamId === owner);
    if (!active) throw new Error(`no captain owns team ${owner}`);
    await expect(
      active.page.locator(`[data-hero-id="${banned}"][data-hero-available]`),
    ).toHaveAttribute('data-hero-available', 'false');
    return active;
  }

  test('drafting at 1440x900 has no clipped rings', async () => {
    test.setTimeout(180_000);
    const { page } = await banFirstHeroAndGetActive();
    await prepareLayoutProbe(page);

    // Suggested heroes at the grid's leading and trailing edges, scaled with a ring.
    for (const attr of ['str', 'agi', 'int', 'all']) {
      const grid = heroButtons(page, attr);
      await suggest(page, grid.first(), 'ban');
      await suggest(page, grid.last(), 'ban');
    }
    await expect(
      page.locator('[data-hero-emphasis="ban"]').first(),
    ).toBeVisible();

    // Search matches carry their own ring.
    await page.getByTestId('herodraft-hero-search').fill('a');
    await page.getByTestId('herodraft-hero-search').blur();
    await sweep(page, '1440x900', 'drafting');

    // A clicked hero is selected under the confirm dialog.
    await page.getByTestId('herodraft-hero-search').fill('');
    const selected = heroButtons(page, 'agi').first();
    await selected.click();
    await expect(page.getByTestId('herodraft-confirm-dialog')).toBeVisible();
    await expect(selected).toHaveAttribute('data-hero-selected', 'true');
    await sweep(page, '1440x900', 'selected');
    await page.getByTestId('herodraft-confirm-cancel').click();

    // The chat panel open over the grid, with history.
    await page.getByTestId('herodraft-chat-toggle').click();
    await expect(page.getByTestId('herodraft-chat-panel')).toBeVisible();
    for (let i = 0; i < 12; i++) await sendChat(page, `ring audit line ${i}`);
    await sweep(page, '1440x900', 'chat');
  });

  test('drafting at 375x667 has no clipped rings', async () => {
    test.setTimeout(120_000);
    const { page } = await banFirstHeroAndGetActive();
    // The grid is hidden below sm; suggest while wide so the chat holds suggestion chips.
    await suggest(page, heroButtons(page, 'str').first(), 'ban');
    await suggest(page, heroButtons(page, 'agi').first(), 'pick');
    await page.setViewportSize(SIZES['375x667']);
    await prepareLayoutProbe(page);
    await expect(
      page.getByTestId('herodraft-small-screen-message'),
    ).toBeVisible();
    await sweep(page, '375x667', 'drafting');

    await page.getByTestId('herodraft-chat-toggle').click();
    await expect(page.getByTestId('herodraft-chat-sheet')).toBeVisible();
    for (let i = 0; i < 12; i++) await sendChat(page, `ring audit line ${i}`);
    await sweep(
      page,
      '375x667',
      'chat',
      page.getByTestId('herodraft-chat-sheet'),
    );
  });

  test('completed draft has no clipped rings', async () => {
    test.setTimeout(180_000);
    const { page, context } = captains[0];
    for (let i = 0; i < 40; i++) {
      const now = await fetchJson<DraftInfo>(
        context,
        `${API_URL}/herodraft/${draft.pk}/`,
      );
      if (now.state === 'completed') break;
      const res = await context.request.post(
        `${API_URL}/tests/herodraft/${draft.pk}/force-timeout/`,
      );
      expect(res.ok(), await res.text()).toBe(true);
    }
    await expect(page.getByTestId('completed-draft-view')).toBeVisible({
      timeout: 15_000,
    });
    await prepareLayoutProbe(page);
    await sweep(page, '375x667', 'completed');
    await sweep(page, '1440x900', 'completed');

    await page.getByTestId('herodraft-history-btn').click();
    const history = page.getByRole('dialog', { name: 'Draft History' });
    await expect(history).toBeVisible();
    await sweep(page, '375x667', 'history', history);
    await sweep(page, '1440x900', 'history', history);
    await page.keyboard.press('Escape');
    await expect(history).toBeHidden();

    await page.getByTestId('completed-draft-view-full').click();
    await expect(page.getByTestId('herodraft-main-area')).toBeVisible();
    await sweep(page, '1440x900', 'full-draft');
  });
});
