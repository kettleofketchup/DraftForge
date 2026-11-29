/**
 * Bracket Badges Tests
 *
 * Tests the bracket badge display functionality for double elimination brackets.
 * Badges show loser paths (A, B, etc.) connecting winners bracket to losers bracket.
 *
 * Uses tournaments configured in the test database:
 * - 'completed_bracket': Tournament with all bracket games completed
 * - 'partial_bracket': Tournament with some games completed
 * - 'pending_bracket': Tournament with no games completed
 *
 * Ported from Cypress: frontend/tests/cypress/e2e/09-bracket/01-bracket-badges.cy.ts
 */

import {
  expect,
  getTournamentByKey,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';

let completedBracketPk: number;
let partialBracketPk: number;
let pendingBracketPk: number;

test.describe('Bracket Badges (e2e)', () => {
  test.beforeAll(async ({ browser }) => {
    // Get tournament PKs by key (stable across populate changes)
    const context = await browser.newContext({ ignoreHTTPSErrors: true });

    const completedBracket = await getTournamentByKey(
      context,
      'completed_bracket',
    );
    const partialBracket = await getTournamentByKey(context, 'partial_bracket');
    const pendingBracket = await getTournamentByKey(context, 'pending_bracket');

    if (!completedBracket) {
      throw new Error('Could not find completed_bracket tournament');
    }
    if (!partialBracket) {
      throw new Error('Could not find partial_bracket tournament');
    }
    if (!pendingBracket) {
      throw new Error('Could not find pending_bracket tournament');
    }

    completedBracketPk = completedBracket.pk;
    partialBracketPk = partialBracket.pk;
    pendingBracketPk = pendingBracket.pk;

    await context.close();
  });

  test.beforeEach(async ({ loginStaff }) => {
    await loginStaff();
  });

  test('@cicd should display bracket with completed games', async ({
    page,
  }) => {
    // Completed Bracket Test has all 6 games completed
    await visitAndWaitForHydration(
      page,
      `/tournament/${completedBracketPk}/games`,
    );

    const bracketTab = page.locator('[data-testid="bracketTab"]');
    await expect(bracketTab).toBeVisible({ timeout: 10000 });

    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });
  });

  test('@cicd should display bracket badges on winners bracket matches', async ({
    page,
  }) => {
    // Completed Bracket Test has completed bracket with badges
    await visitAndWaitForHydration(
      page,
      `/tournament/${completedBracketPk}/games`,
    );

    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });

    // Winners R1 matches with loser paths carry right-side badges: A on the first, B on the second.
    const badgeARight = page.locator('[data-testid="bracket-badge-A-right"]');
    await expect(badgeARight).toBeAttached({ timeout: 10000 });

    const badgeBRight = page.locator('[data-testid="bracket-badge-B-right"]');
    await expect(badgeBRight).toBeAttached();
  });

  test('@cicd should display corresponding badges on losers bracket slots', async ({
    page,
  }) => {
    await visitAndWaitForHydration(
      page,
      `/tournament/${completedBracketPk}/games`,
    );

    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });

    // Losers R1 match should have badges on the left indicating where teams came from
    // Badge A on top slot (radiant team)
    const badgeALeftTop = page.locator(
      '[data-testid="bracket-badge-A-left-top"]',
    );
    await expect(badgeALeftTop).toBeAttached({ timeout: 10000 });

    // Badge B on bottom slot (dire team)
    const badgeBLeftBottom = page.locator(
      '[data-testid="bracket-badge-B-left-bottom"]',
    );
    await expect(badgeBLeftBottom).toBeAttached();
  });

  test('@cicd should show badge letters with distinct colors', async ({
    page,
  }) => {
    await visitAndWaitForHydration(
      page,
      `/tournament/${completedBracketPk}/games`,
    );

    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });

    // first(): a letter can appear on more than one badge.
    const badgeLetterA = page
      .locator('[data-testid="bracket-badge-letter-A"]')
      .first();
    await expect(badgeLetterA).toBeAttached();
    await expect(badgeLetterA).toContainText('A');

    const badgeLetterB = page
      .locator('[data-testid="bracket-badge-letter-B"]')
      .first();
    await expect(badgeLetterB).toBeAttached();
    await expect(badgeLetterB).toContainText('B');

    const background = (el: Element) => getComputedStyle(el).backgroundColor;
    expect(await badgeLetterA.evaluate(background)).not.toBe(
      await badgeLetterB.evaluate(background),
    );
  });

  test('@cicd should letter the 4-team winners final C on both ends of its loser path', async ({
    page,
  }) => {
    await visitAndWaitForHydration(
      page,
      `/tournament/${completedBracketPk}/games`,
    );
    await expect(page.locator('[data-testid="bracketContainer"]')).toBeVisible({
      timeout: 15000,
    });

    const winnersFinal = page.locator(
      '[data-testid="bracket-match-node"][data-bracket-type="winners"][data-round="2"][data-position="0"]',
    );
    const losersFinal = page.locator(
      '[data-testid="bracket-match-node"][data-bracket-type="losers"][data-round="2"][data-position="0"]',
    );
    await expect(
      winnersFinal.locator('[data-testid="bracket-badge-C-right"]'),
    ).toBeVisible({ timeout: 10000 });
    await expect(
      losersFinal.locator('[data-testid="bracket-badge-C-left-bottom"]'),
    ).toBeVisible();
    await expect
      .poll(async () =>
        (
          await page
            .locator('[data-testid^="bracket-badge-letter-"]')
            .allInnerTexts()
        ).sort(),
      )
      .toEqual(['A', 'A', 'B', 'B', 'C', 'C']);
  });

  test('@cicd should show Winners Bracket label', async ({ page }) => {
    await visitAndWaitForHydration(
      page,
      `/tournament/${completedBracketPk}/games`,
    );

    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });

    // ReactFlow panel should show Winners Bracket label
    await expect(page.locator('text=Winners Bracket')).toBeVisible();
  });

  test('@cicd should show Losers Bracket divider', async ({ page }) => {
    await visitAndWaitForHydration(
      page,
      `/tournament/${completedBracketPk}/games`,
    );

    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });

    // Divider node should show Losers Bracket label
    await expect(page.locator('text=Losers Bracket')).toBeVisible();
  });

  test('@cicd should handle tournament with partial bracket', async ({
    page,
  }) => {
    // Partial Bracket Test has 2 games completed, 4 pending
    await visitAndWaitForHydration(
      page,
      `/tournament/${partialBracketPk}/games`,
    );

    const bracketTab = page.locator('[data-testid="bracketTab"]');
    await expect(bracketTab).toBeVisible({ timeout: 10000 });

    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });

    // Winners R1 badges should still be present (structure exists)
    const badgeARight = page.locator('[data-testid="bracket-badge-A-right"]');
    await expect(badgeARight).toBeAttached();
  });

  test('@cicd should handle tournament with no bracket games', async ({
    page,
  }) => {
    // Pending Bracket Test has 0 games completed
    await visitAndWaitForHydration(
      page,
      `/tournament/${pendingBracketPk}/games`,
    );

    const bracketTab = page.locator('[data-testid="bracketTab"]');
    await expect(bracketTab).toBeVisible({ timeout: 10000 });

    // Bracket structure renders even with no games played.
    const bracketContainer = page.locator('[data-testid="bracketContainer"]');
    await expect(bracketContainer).toBeVisible({ timeout: 15000 });
  });
});
