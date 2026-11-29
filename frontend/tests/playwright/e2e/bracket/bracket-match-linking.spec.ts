/**
 * Bracket Match Linking Tests
 *
 * Tests the flow of linking Steam matches to bracket games:
 * - Opening MatchStatsModal from bracket
 * - Opening LinkSteamMatchModal from MatchStatsModal
 * - Searching and filtering matches
 * - Linking and unlinking matches
 *
 * Uses "Bracket Linking Test" created by populate_bracket_linking_scenario():
 * a pending 4-team double-elimination bracket whose winners R1 P0 game
 * (Link Alpha vs Link Beta) has six seeded DTX League matches,
 * 9100000001-02 all players, 03-04 captains plus, 05-06 captains only.
 * Winners R1 P1 is Link Gamma vs Link Delta.
 *
 * Only the link/unlink tests write, and only 9100000005/06; they unlink
 * both winners R1 games before and after each test.
 */

import type { Locator, Page } from '@playwright/test';
import {
  expect,
  getTournamentByKey,
  loginAsUser,
  postWithCsrf,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { getCsrfToken } from '../../fixtures/events';

let tournamentPk: number;

const WR1_P0 = 0;
const WR1_P1 = 1;
const ALL_PLAYERS_MATCH = '9100000001';
const SEARCH_MATCH = '9100000002';
const LINK_MATCH_P0 = '9100000005';
const LINK_MATCH_P1 = '9100000006';

function winnersR1Node(page: Page, position: number): Locator {
  return page.locator(
    `[data-testid="bracket-match-node"][data-bracket-type="winners"][data-round="1"][data-position="${position}"]`,
  );
}

async function loadBracket(page: Page): Promise<void> {
  await visitAndWaitForHydration(page, `/tournament/${tournamentPk}/games`);
  await expect(page.locator('[data-testid="bracketContainer"]')).toBeVisible({
    timeout: 15000,
  });
}

async function openMatchModal(page: Page, position: number): Promise<void> {
  const node = winnersR1Node(page, position);
  await expect(node).toBeVisible({ timeout: 10000 });
  await node.click();
  await expect(
    page.locator('[data-testid="match-details-header"]'),
  ).toBeVisible({ timeout: 5000 });
}

async function openLinkModal(page: Page, position: number): Promise<Locator> {
  await openMatchModal(page, position);
  await page.locator('[data-testid="link-steam-match-btn"]').click();
  const modal = page.locator('[data-testid="link-steam-match-modal"]');
  await expect(modal).toBeVisible({ timeout: 5000 });
  return modal;
}

/** Narrow the suggestions to one match and wait for its card. */
async function searchForMatch(
  modal: Locator,
  matchId: string,
): Promise<Locator> {
  await modal.locator('[data-testid="match-search-input"]').fill(matchId);
  const cards = modal.locator('[data-testid="match-card"]');
  await expect(cards).toHaveCount(1, { timeout: 10000 });
  await expect(cards.first()).toContainText(`Match #${matchId}`);
  return cards.first();
}

async function winnersR1GamePks(page: Page): Promise<number[]> {
  const resp = await page
    .context()
    .request.get(`/api/bracket/tournaments/${tournamentPk}/`);
  expect(resp.status()).toBe(200);
  const games = (await resp.json()).matches as Array<{
    pk: number;
    bracket_type: string;
    round: number;
  }>;
  return games
    .filter((g) => g.bracket_type === 'winners' && g.round === 1)
    .map((g) => g.pk);
}

async function unlinkWinnersR1(page: Page): Promise<void> {
  const csrf = await getCsrfToken(page.context());
  for (const pk of await winnersR1GamePks(page)) {
    const resp = await page
      .context()
      .request.delete(`/api/steam/games/${pk}/unlink-match/`, {
        headers: { 'X-CSRFToken': csrf },
      });
    expect(resp.status()).toBe(200);
  }
}

test.describe('Bracket Match Linking (e2e)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    const tournament = await getTournamentByKey(context, 'bracket_linking');
    if (!tournament) {
      throw new Error('Could not find bracket_linking tournament');
    }
    tournamentPk = tournament.pk;
    await context.close();
  });

  test.describe('Staff User Tests', () => {
    test.beforeEach(async ({ loginStaff }) => {
      await loginStaff();
    });

    test.describe('Navigation to Link Modal', () => {
      test('@cicd should show the seeded double-elimination bracket', async ({
        page,
      }) => {
        await loadBracket(page);

        await expect(
          page.locator('[data-testid="bracket-match-node"]'),
        ).toHaveCount(6, { timeout: 10000 });
        for (const position of [WR1_P0, WR1_P1]) {
          const node = winnersR1Node(page, position);
          await expect(
            node.locator('[data-testid^="bracket-team-slot-"]'),
          ).toHaveCount(2);
          await expect(node.locator('[data-team-status="empty"]')).toHaveCount(
            0,
          );
        }
      });

      test('@cicd should display bracket with pending games', async ({
        page,
      }) => {
        await loadBracket(page);

        for (const position of [WR1_P0, WR1_P1]) {
          await expect(winnersR1Node(page, position)).toContainText('Upcoming');
        }
      });

      test('@cicd should open MatchStatsModal when clicking a bracket match node', async ({
        page,
      }) => {
        await loadBracket(page);
        await openMatchModal(page, WR1_P0);
      });

      test('@cicd should show Link Steam Match button in MatchStatsModal for staff', async ({
        page,
      }) => {
        await loadBracket(page);
        await openMatchModal(page, WR1_P0);

        await expect(
          page.locator('[data-testid="link-steam-match-btn"]'),
        ).toBeVisible();
      });

      test('@cicd should open LinkSteamMatchModal when clicking link button', async ({
        page,
      }) => {
        await loadBracket(page);
        const modal = await openLinkModal(page, WR1_P0);

        await expect(modal.getByRole('heading')).toHaveText('Link Steam Match');
      });
    });

    test.describe('Match Suggestions Display', () => {
      let modal: Locator;

      test.beforeEach(async ({ page }) => {
        await loadBracket(page);
        modal = await openLinkModal(page, WR1_P0);
      });

      test('@cicd should display match suggestions grouped by tier', async () => {
        const allPlayers = modal.locator('[data-testid="tier-all_players"]');
        await expect(allPlayers).toBeVisible({ timeout: 10000 });
        await expect(allPlayers).toContainText(`Match #${ALL_PLAYERS_MATCH}`);
        await expect(
          modal.locator('[data-testid="tier-captains_plus"]'),
        ).toBeVisible();
      });

      test('@cicd should display match cards with details', async () => {
        const firstCard = modal.locator('[data-testid="match-card"]').first();
        await expect(firstCard).toBeVisible({ timeout: 10000 });
        await expect(firstCard).toContainText(/Match #\d+/);
        await expect(firstCard).toContainText('players');
      });

      test('@cicd should have search input', async () => {
        await expect(
          modal.locator('[data-testid="match-search-input"]'),
        ).toBeVisible();
      });

      test('@cicd should have link buttons on match cards', async () => {
        const firstCard = modal.locator('[data-testid="match-card"]').first();
        await expect(firstCard).toBeVisible({ timeout: 10000 });
        await expect(
          firstCard.locator('[data-testid="link-btn"]'),
        ).toBeEnabled();
      });
    });

    test.describe('Search Functionality', () => {
      let modal: Locator;

      test.beforeEach(async ({ page }) => {
        await loadBracket(page);
        modal = await openLinkModal(page, WR1_P1);
      });

      test('@cicd should filter matches when searching by match ID', async () => {
        await expect(
          modal.locator('[data-testid="match-card"]').nth(1),
        ).toBeVisible({ timeout: 10000 });

        await searchForMatch(modal, SEARCH_MATCH);
      });

      test('@cicd should show no matches message for non-existent match ID', async () => {
        await modal
          .locator('[data-testid="match-search-input"]')
          .fill('9999999999999');

        await expect(modal.getByText('No matches found')).toBeVisible({
          timeout: 5000,
        });
        await expect(modal.locator('[data-testid="match-card"]')).toHaveCount(
          0,
        );
      });
    });

    test.describe('Link and Unlink Flow', () => {
      // Two tests share WR1 P1; run this group in order on one worker.
      test.describe.configure({ mode: 'default' });

      test.beforeEach(async ({ page }) => {
        await unlinkWinnersR1(page);
      });

      test.afterEach(async ({ page }) => {
        await unlinkWinnersR1(page);
      });

      test('@cicd should link a match when clicking Link button', async ({
        page,
      }) => {
        await loadBracket(page);
        const modal = await openLinkModal(page, WR1_P0);
        await expect(
          modal.locator('[data-testid="currently-linked"]'),
        ).toHaveCount(0);

        const card = await searchForMatch(modal, LINK_MATCH_P0);
        await card.locator('[data-testid="link-btn"]').click();
        await expect(modal).toBeHidden();

        await page.locator('[data-testid="link-steam-match-btn"]').click();
        await expect(modal).toBeVisible({ timeout: 5000 });
        await expect(
          modal.locator('[data-testid="currently-linked"]'),
        ).toContainText(`Match #${LINK_MATCH_P0}`, { timeout: 5000 });
      });

      test('@cicd should show Currently Linked section when match is linked', async ({
        page,
      }) => {
        await loadBracket(page);
        const modal = await openLinkModal(page, WR1_P1);

        const card = await searchForMatch(modal, LINK_MATCH_P1);
        await card.locator('[data-testid="link-btn"]').click();
        await expect(modal).toBeHidden();

        await page.locator('[data-testid="link-steam-match-btn"]').click();
        await expect(modal).toBeVisible({ timeout: 5000 });
        await expect(
          modal.locator('[data-testid="currently-linked"]'),
        ).toBeVisible({
          timeout: 5000,
        });
        await expect(modal.locator('[data-testid="unlink-btn"]')).toBeVisible();
      });

      test('@cicd should unlink a match when clicking Unlink button', async ({
        page,
        context,
      }) => {
        const [, p1GamePk] = await winnersR1GamePks(page);
        const linkResp = await postWithCsrf(
          context,
          `/api/steam/games/${p1GamePk}/link-match/`,
          { match_id: Number(LINK_MATCH_P1) },
        );
        expect(linkResp.status()).toBe(200);

        await loadBracket(page);
        const modal = await openLinkModal(page, WR1_P1);
        const linked = modal.locator('[data-testid="currently-linked"]');
        await expect(linked).toContainText(`Match #${LINK_MATCH_P1}`, {
          timeout: 10000,
        });

        await modal.locator('[data-testid="unlink-btn"]').click();
        await expect(linked).toBeHidden({ timeout: 5000 });

        const game = await context.request.get(
          `/api/steam/games/${p1GamePk}/match-suggestions/`,
        );
        expect((await game.json()).linked_match_id).toBeNull();
      });
    });

    test.describe('View Details Functionality', () => {
      test('@cicd should open Dota match stats modal when clicking View Details', async ({
        page,
      }) => {
        await loadBracket(page);
        const modal = await openLinkModal(page, WR1_P0);
        const card = await searchForMatch(modal, ALL_PLAYERS_MATCH);

        await card.locator('[data-testid="view-details-btn"]').click();

        const dialog = page.locator('[role="dialog"]').last();
        await expect(dialog).toContainText(`Match ${ALL_PLAYERS_MATCH}`, {
          timeout: 10000,
        });
        await expect(
          dialog.locator('[data-testid="player-stats-radiant"]'),
        ).toBeVisible();
        await expect(
          dialog.locator('[data-testid="player-stats-dire"]'),
        ).toBeVisible();
      });
    });
  });

  test.describe('Non-Staff User Access', () => {
    // A player in this tournament, not the shared regular user: other specs
    // promote that user (add-admin-to-org.spec.ts makes them a DTX admin).
    test.beforeEach(async ({ context }) => {
      const resp = await context.request.get(
        `/api/bracket/tournaments/${tournamentPk}/`,
      );
      expect(resp.status()).toBe(200);
      const games = (await resp.json()).matches as Array<{
        bracket_type: string;
        round: number;
        position: number;
        radiant_team: { captain: { pk: number } } | null;
      }>;
      const game = games.find(
        (g) =>
          g.bracket_type === 'winners' &&
          g.round === 1 &&
          g.position === WR1_P0,
      );
      const captainPk = game?.radiant_team?.captain.pk;
      if (!captainPk) throw new Error('winners R1 P0 radiant captain missing');
      await loginAsUser(context, captainPk);

      const me = await (await context.request.get('/api/current_user')).json();
      expect(me).toMatchObject({
        is_staff: false,
        is_superuser: false,
        admin_organization_ids: [],
        staff_organization_ids: [],
        admin_league_ids: [],
        staff_league_ids: [],
      });
    });

    test('@cicd should not show Link Steam Match button for non-staff users', async ({
      page,
    }) => {
      await loadBracket(page);
      await openMatchModal(page, WR1_P0);

      await expect(
        page.locator('[data-testid="link-steam-match-btn"]'),
      ).toHaveCount(0);
    });
  });
});
