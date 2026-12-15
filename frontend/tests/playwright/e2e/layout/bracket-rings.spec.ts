import type { BrowserContext, Locator, Page } from '@playwright/test';

import {
  expect,
  loginAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { postWithCsrf } from '../../fixtures/events';
import {
  expectBoxInside,
  formatReports,
  loadKnownFindings,
  partitionFindings,
  prepareLayoutProbe,
  RING_EXCLUDE,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';

/**
 * The bracket canvas (a selected node) and its dialogs, swept for rings, outlines and
 * hover/focus growth a clip container cuts: Match Details for a completed match (winner
 * card) and for a pending one with a lobby result (suggested winner button), Link Steam
 * Match with the linked card, and the Dota match stats. Runs on Bracket Complete, which
 * no other spec uses; the reset recreates it and the grand final is reopened.
 */
test.describe.configure({ mode: 'default', retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

const OVERLAYS =
  '[data-slot=tooltip-content],[data-slot=popover-content],' +
  '[data-slot=select-content],[data-slot=hover-card-content],[role=menu]';

interface BracketTeam {
  pk: number;
  name: string;
}

interface BracketGame {
  pk: number;
  round: number;
  position: number;
  bracket_type: string;
  status: string;
  radiant_team: BracketTeam | null;
  dire_team: BracketTeam | null;
}

let tournamentPk = 0;
let completed: BracketGame;
let finals: BracketGame;

async function bracketGames(context: BrowserContext): Promise<BracketGame[]> {
  const res = await context.request.get(
    `${API_URL}/bracket/tournaments/${tournamentPk}/`,
  );
  expect(res.ok(), `bracket ${tournamentPk}: ${res.status()}`).toBe(true);
  return ((await res.json()) as { matches: BracketGame[] }).matches;
}

test.beforeAll(async ({ browser }) => {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    await loginAdmin(context);
    const reset = await context.request.post(
      `${API_URL}/tests/reset-tournament/bracket_complete/`,
    );
    expect(reset.ok(), `reset: ${reset.status()}`).toBe(true);
    tournamentPk = ((await reset.json()) as { pk: number }).pk;

    const games = await bracketGames(context);
    const gf = games.find((g) => g.bracket_type === 'grand_finals');
    expect(gf, 'grand final').toBeTruthy();
    const unset = await postWithCsrf(
      context,
      `${API_URL}/bracket/games/${gf!.pk}/advance-winner/`,
      { winner: null },
    );
    expect(unset.ok(), `reopen grand final: ${unset.status()}`).toBe(true);

    const after = await bracketGames(context);
    finals = after.find((g) => g.pk === gf!.pk)!;
    expect(finals.radiant_team && finals.dire_team).toBeTruthy();
    completed = after.find(
      (g) => g.bracket_type === 'winners' && g.round === 1 && g.position === 0,
    )!;
    expect(completed.status).toBe('completed');
  } finally {
    await context.close();
  }
});

function node(page: Page, gamePk: number): Locator {
  return page.locator(
    `[data-testid="bracket-match-node"][data-game-pk="${gamePk}"]`,
  );
}

async function openBracket(page: Page, vp: Vp): Promise<void> {
  await page.setViewportSize(SIZES[vp]);
  await visitAndWaitForHydration(page, `/tournament/${tournamentPk}/games`);
  await expect(page.getByTestId('bracketContainer')).toBeVisible({
    timeout: 20_000,
  });
  await expect(page.getByTestId('bracket-match-node').first()).toBeVisible();
  await page.waitForLoadState('networkidle');
  await prepareLayoutProbe(page);
}

async function openMatch(page: Page, gamePk: number): Promise<Locator> {
  await node(page, gamePk).click();
  const dialog = page.getByTestId('matchStatsModal');
  await expect(dialog).toBeVisible();
  await page.waitForLoadState('networkidle');
  return dialog;
}

/** Gives the game's lobby a provisional result for `teamId`, so a winner button is suggested. */
async function fakeLobbyResult(
  page: Page,
  game: BracketGame,
  teamId: number,
): Promise<void> {
  const now = new Date().toISOString();
  const team = (t: BracketTeam | null) => t && { id: t.pk, name: t.name };
  await page.route(`**/api/games/${game.pk}/lobby/`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const real = (await (await route.fetch()).json()) as Record<
      string,
      unknown
    >;
    await route.fulfill({
      json: {
        ...real,
        lobby: {
          id: 1,
          state: 'finished',
          ended: true,
          match_id: null,
          radiant_team: team(game.radiant_team),
          dire_team: team(game.dire_team),
          provisional_winner_side:
            teamId === game.radiant_team?.pk ? 'radiant' : 'dire',
          provisional_winner_team_id: teamId,
          provisional_outcome_name: null,
          provisional_scored: true,
          duration_seconds: 1800,
          match_started_at: now,
          match_ended_at: now,
          updated_at: now,
        },
      },
    });
  });
}

/**
 * Test players have no Steam history, so suggestions are empty; this lists the linked
 * match and one other as same-day suggestions.
 */
async function fakeSuggestions(page: Page): Promise<void> {
  await page.route(
    '**/api/steam/games/*/match-suggestions/**',
    async (route) => {
      const real = (await (await route.fetch()).json()) as {
        linked_match_id: number | null;
      };
      const linked = real.linked_match_id;
      expect(linked, 'the completed game has a linked match').toBeTruthy();
      const start = Math.floor(Date.now() / 1000) - 3600;
      const player = (slot: number, captain: boolean) => ({
        steam_id: 76561198000000000 + slot,
        user_id: null,
        username: null,
        avatar: null,
        hero_id: 1 + slot,
        player_slot: slot,
        is_radiant: slot < 128,
        is_captain: captain,
      });
      const suggestion = (matchId: number, offset: number) => ({
        match_id: matchId,
        start_time: start - offset,
        duration: 2400,
        radiant_win: true,
        tier: 'all_players',
        tier_display: 'All players',
        player_overlap: 10,
        radiant_captain: null,
        dire_captain: null,
        matched_players: [player(0, true), player(1, false), player(128, true)],
      });
      await route.fulfill({
        json: {
          ...real,
          suggestions: [suggestion(linked!, 0), suggestion(linked! + 1, 600)],
        },
      });
    },
  );
}

/** Sweeps `root` and checks it against the quarantine as `bracket:<name>`. */
async function sweep(
  page: Page,
  vp: Vp,
  name: string,
  root: Locator,
  exclude: string,
): Promise<void> {
  await page.evaluate(() =>
    document
      .querySelectorAll('[data-ring-root]')
      .forEach((el) => el.removeAttribute('data-ring-root')),
  );
  await root.evaluate((el) => el.setAttribute('data-ring-root', ''));
  const rings = await sweepRings(page, { root: '[data-ring-root]', exclude });
  const reports = [ringOnlyReport(SIZES[vp], rings)];
  const { fresh, matched, stale } = partitionFindings(
    reports,
    `bracket:${name}`,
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
    .soft(fresh, `bracket:${name}\n${formatReports(reports, matched)}`)
    .toEqual([]);
}

test.describe('bracket ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const vp of VIEWPORTS) {
    test(`unknown lineup header stays inside the node at ${vp}`, async ({
      page,
    }) => {
      await page.route(
        `**/api/bracket/tournaments/${tournamentPk}/`,
        async (route) => {
          const response = await route.fetch();
          const body = (await response.json()) as { matches: BracketGame[] };
          await route.fulfill({
            response,
            json: {
              ...body,
              matches: body.matches.map((game) =>
                game.pk === finals.pk
                  ? {
                      ...game,
                      status: 'pending',
                      lineup: {
                        status: 'unknown_pre_rollout',
                        version: 0,
                        available: false,
                        active_revision_id: null,
                        kind: null,
                        recorded_at: null,
                        radiant: null,
                        dire: null,
                        winner_side: null,
                      },
                    }
                  : game,
              ),
            },
          });
        },
      );
      await openBracket(page, vp);
      const match = node(page, finals.pk);
      await expect(match.getByTestId('match-current-teams')).toBeVisible();
      const header = match.locator('header');
      const status = header.locator('[data-slot="badge"]').last();
      await expect(status).toHaveText('Upcoming');
      const bounds = await match.boundingBox();
      expect(bounds).not.toBeNull();
      const parts = header.locator(
        '[data-slot="base-node-title"], [data-slot="badge"]',
      );
      await expect(parts).toHaveCount(3);
      for (const part of await parts.all()) {
        const box = await part.boundingBox();
        expect(box).not.toBeNull();
        expect(box!.x).toBeGreaterThanOrEqual(bounds!.x - 0.5);
        expect(box!.x + box!.width).toBeLessThanOrEqual(
          bounds!.x + bounds!.width + 0.5,
        );
        expect(box!.y).toBeGreaterThanOrEqual(bounds!.y - 0.5);
        expect(box!.y + box!.height).toBeLessThanOrEqual(
          bounds!.y + bounds!.height + 0.5,
        );
      }
    });

    test(`bracket canvas with a selected node at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await openBracket(page, vp);
      await openMatch(page, completed.pk);
      await page.getByTestId('dialog-close-button').click();
      await expect(page.getByTestId('matchStatsModal')).toBeHidden();
      await expect(
        page.locator(
          '.react-flow__node.selected [data-testid="bracket-match-node"]',
        ),
      ).toHaveAttribute('data-game-pk', String(completed.pk));
      await sweep(
        page,
        vp,
        'canvas',
        page.getByTestId('bracketContainer'),
        RING_EXCLUDE,
      );
    });

    test(`match details with a winner at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await openBracket(page, vp);
      const dialog = await openMatch(page, completed.pk);
      await expect(dialog.getByTestId('match-status-final')).toBeVisible();
      await expect(dialog.getByText('Winner', { exact: true })).toBeVisible();
      await sweep(page, vp, 'match-details-winner', dialog, OVERLAYS);
    });

    test(`match details with a lobby result at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await fakeLobbyResult(page, finals, finals.radiant_team!.pk);
      await openBracket(page, vp);
      const dialog = await openMatch(page, finals.pk);
      await expect(dialog.getByTestId('radiantWinsButton')).toHaveAttribute(
        'data-lobby-suggested',
        'true',
      );
      await sweep(page, vp, 'match-details-lobby-result', dialog, OVERLAYS);
      for (const id of ['radiantWinsButton', 'direWinsButton']) {
        await expectBoxInside(dialog.getByTestId(id), dialog, id);
      }
    });

    test(`link steam match with the linked card at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await fakeSuggestions(page);
      await openBracket(page, vp);
      const details = await openMatch(page, completed.pk);
      await details.getByTestId('link-steam-match-btn').click();
      const dialog = page.getByTestId('link-steam-match-modal');
      await expect(dialog).toBeVisible();
      await expect(dialog.getByTestId('currently-linked')).toBeVisible();
      await expect(
        dialog.getByTestId('link-btn').filter({ hasText: 'Linked' }),
      ).toBeVisible({ timeout: 15_000 });
      await page.waitForLoadState('networkidle');
      await sweep(page, vp, 'link-steam-match', dialog, OVERLAYS);
    });

    test(`dota match stats at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await openBracket(page, vp);
      const details = await openMatch(page, completed.pk);
      await details.getByRole('button', { name: 'View Stats' }).click();
      const dialog = page
        .locator('[role=dialog]')
        .filter({ hasText: 'RADIANT' })
        .last();
      await expect(dialog).toBeVisible({ timeout: 15_000 });
      await expect(
        dialog.getByRole('link', { name: /Dotabuff/ }),
      ).toBeVisible();
      await page.waitForLoadState('networkidle');
      await sweep(page, vp, 'dota-match-stats', dialog, OVERLAYS);
    });
  }
});
