/**
 * League Page Matches Tab Tests
 *
 * Tests the matches tab functionality on league pages.
 * Verifies that matches display correctly and filtering works.
 *
 * Uses the first available league from the database.
 *
 * Ported from Cypress: frontend/tests/cypress/e2e/10-leagues/03-matches.cy.ts
 */

import { expect, getFirstLeague, LeaguePage, test } from '../../fixtures';

let testLeagueId: number;

// File level, so every describe gets the league even when it runs alone in a worker.
test.beforeAll(async ({ browser }) => {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const league = await getFirstLeague(context);
  if (!league) {
    throw new Error(
      'No leagues found in database. Run just db::populate::all first.',
    );
  }
  testLeagueId = league.pk;
  await context.close();
});

test.describe('League Page - Matches Tab (e2e) (@cicd)', () => {
  test.beforeEach(async ({ loginAdmin }) => {
    await loginAdmin();
  });

  test('should display matches list', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'matches');

    await expect(
      page.locator('[data-testid="league-matches-heading"]'),
    ).toBeVisible({ timeout: 10000 });
  });

  test('should have Steam linked filter button', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'matches');

    await expect(leaguePage.steamLinkedFilterButton).toBeVisible({
      timeout: 10000,
    });
  });

  test('should toggle Steam linked filter', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'matches');

    await leaguePage.toggleSteamLinkedFilter();

    // Button should change state (have check icon or different variant)
    const isActive = await leaguePage.isSteamLinkedFilterActive();
    expect(isActive).toBe(true);

    await leaguePage.toggleSteamLinkedFilter();

    // Button should be back to outline variant
    const isActiveAfter = await leaguePage.isSteamLinkedFilterActive();
    expect(isActiveAfter).toBe(false);
  });

  test('should show empty state when no matches', async ({ page }) => {
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'matches');

    await page.waitForLoadState('networkidle');

    // Either matches are shown or empty state is shown
    const matchCardCount = await leaguePage.getMatchCardCount();
    const hasEmptyState = await page
      .locator('[data-testid="league-matches-empty-state"]')
      .isVisible()
      .catch(() => false);

    expect(matchCardCount > 0 || hasEmptyState).toBe(true);
  });

  test('should load matches via API', async ({ page }) => {
    // Set up BOTH request and response waits BEFORE navigation to avoid race conditions
    const matchesRequestPromise = page.waitForRequest(
      (request) =>
        request.url().includes(`/leagues/${testLeagueId}/matches/`) &&
        request.method() === 'GET',
    );
    const matchesResponsePromise = page.waitForResponse(
      (response) =>
        response.url().includes(`/leagues/${testLeagueId}/matches/`) &&
        (response.status() === 200 || response.status() === 304),
    );

    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'matches');

    const [request, response] = await Promise.all([
      matchesRequestPromise,
      matchesResponsePromise,
    ]);

    expect(request).toBeDefined();
    expect(request.url()).toContain(`/leagues/${testLeagueId}/matches/`);
    expect([200, 304]).toContain(response.status());
  });
});

test.describe('League Match Card (e2e) (@cicd)', () => {
  test.beforeEach(async ({ page, loginAdmin }) => {
    await loginAdmin();
    const leaguePage = new LeaguePage(page);
    await leaguePage.goto(testLeagueId, 'matches');
  });

  test('should display match cards if matches exist', async ({ page }) => {
    const leaguePage = new LeaguePage(page);

    // The heading renders once the matches request settles.
    await expect(
      page.locator('[data-testid="league-matches-heading"]'),
    ).toBeVisible();

    const matchCardCount = await leaguePage.getMatchCardCount();

    if (matchCardCount > 0) {
      await leaguePage.matchCards
        .first()
        .waitFor({ state: 'visible', timeout: 10000 });
      await expect(leaguePage.matchCards.first()).toBeVisible();
    } else {
      console.log(
        'No match cards found - this is expected if no matches exist',
      );
    }
  });
});
