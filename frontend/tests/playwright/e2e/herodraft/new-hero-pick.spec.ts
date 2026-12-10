import { expect, test } from '@playwright/test';
import { loginAsDiscordId, waitForHydration } from '../../fixtures/auth';
import { API_URL, BASE_URL } from '../../fixtures/base-url';
import { launchChromium } from '../../fixtures/browser';
import { HeroDraftPage } from '../../helpers/HeroDraftPage';

/**
 * Heroes added after the original roster (Largo 155, Bex 150) can be picked in
 * Captain's Mode. Largo regressed when ALL_HERO_IDS was hardcoded to 1-138; Bex
 * arrived with the dota@2 catalog. The first two actions both belong to the
 * first team, so one captain takes both heroes.
 */
test.describe('@cicd New Hero Pick', () => {
  test('should be able to pick Largo (ID 155) and Bex (ID 150) in draft', async () => {
    // Set longer timeout for this test
    test.setTimeout(120000);

    const browser = await launchChromium({
      headless: true,
      args: [
        '--disable-web-security',
        '--ignore-certificate-errors',
        '--no-sandbox',
      ],
    });

    const contextA = await browser.newContext({ ignoreHTTPSErrors: true });
    const contextB = await browser.newContext({ ignoreHTTPSErrors: true });
    const pageA = await contextA.newPage();
    const pageB = await contextB.newPage();

    try {
      // Get test draft info
      const response = await contextA.request.get(
        `${API_URL}/tests/herodraft-by-key/two_captain_test/`,
        { failOnStatusCode: false, timeout: 10000 },
      );

      if (!response.ok()) {
        throw new Error(`Failed to get test data: ${response.status()}`);
      }

      const testInfo = await response.json();
      const draftPk = testInfo.pk;
      const teams = testInfo.draft_teams;

      console.log(`   Draft PK: ${draftPk}`);
      console.log(`   Captain A: ${teams[0].captain.username}`);
      console.log(`   Captain B: ${teams[1].captain.username}`);

      // Reset draft to waiting state
      await contextA.request.post(
        `${API_URL}/tests/herodraft/${draftPk}/reset/`,
        { failOnStatusCode: false },
      );

      // Login both captains
      await loginAsDiscordId(contextA, teams[0].captain.discordId);
      await loginAsDiscordId(contextB, teams[1].captain.discordId);

      // Navigate to match page
      const tournamentPk = testInfo.game.tournament_pk;
      const gamePk = testInfo.game.pk;
      const matchUrl = `${BASE_URL}/tournament/${tournamentPk}/bracket/match/${gamePk}`;

      await Promise.all([pageA.goto(matchUrl), pageB.goto(matchUrl)]);
      await Promise.all([waitForHydration(pageA), waitForHydration(pageB)]);

      // Click Start Draft
      const startBtn = (page: any) => page.getByTestId('view-draft-btn');
      await Promise.all([startBtn(pageA).click(), startBtn(pageB).click()]);

      const draftPageA = new HeroDraftPage(pageA);
      const draftPageB = new HeroDraftPage(pageB);

      await Promise.all([draftPageA.waitForModal(), draftPageB.waitForModal()]);
      console.log('   Both captains opened draft modal');

      // Wait for WebSocket connections
      await Promise.all([
        draftPageA.waitForConnection(),
        draftPageB.waitForConnection(),
      ]);

      // Both click ready
      await draftPageA.clickReady();
      await draftPageB.clickReady();
      console.log('   Both captains ready');

      // Wait for rolling phase
      await Promise.all([
        draftPageA.waitForPhaseTransition('rolling', 15000),
        draftPageB.waitForPhaseTransition('rolling', 15000),
      ]);

      // Flip coin
      await draftPageA.flipCoinButton.waitFor({
        state: 'visible',
        timeout: 15000,
      });
      await draftPageA.clickFlipCoin();
      console.log('   Coin flipped');

      // Wait for choosing phase
      await Promise.all([
        draftPageA.waitForPhaseTransition('choosing', 15000),
        draftPageB.waitForPhaseTransition('choosing', 15000),
      ]);

      // Winner chooses first pick
      const winnerChoices = pageA.locator(
        '[data-testid="herodraft-winner-choices"]',
      );
      const isAWinner = await winnerChoices.isVisible().catch(() => false);

      if (isAWinner) {
        await draftPageA.selectWinnerChoice('first_pick');
        const loserChoices = pageB.locator(
          '[data-testid="herodraft-loser-choices"]',
        );
        await loserChoices.waitFor({ state: 'visible', timeout: 10000 });
        await draftPageB.selectLoserChoice('radiant');
      } else {
        await draftPageB.selectWinnerChoice('first_pick');
        const loserChoices = pageA.locator(
          '[data-testid="herodraft-loser-choices"]',
        );
        await loserChoices.waitFor({ state: 'visible', timeout: 10000 });
        await draftPageA.selectLoserChoice('radiant');
      }

      console.log('   Choices made');

      // Wait for drafting phase
      await Promise.all([
        draftPageA.waitForPhaseTransition('drafting', 15000),
        draftPageB.waitForPhaseTransition('drafting', 15000),
      ]);
      console.log('   Drafting phase started');

      // Determine current picker using the helper's isMyTurn method
      const isAMyTurn = await draftPageA.isMyTurn();
      const currentPicker = isAMyTurn ? draftPageA : draftPageB;
      console.log(`   Current picker is: Captain ${isAMyTurn ? 'A' : 'B'}`);

      // =====================================================
      // THE ACTUAL TEST: Try to pick Largo (hero ID 155)
      // =====================================================
      console.log('   Attempting to pick Largo (ID 155)...');

      // First verify Largo button exists and is available
      const largoButton = currentPicker.page.locator(
        '[data-testid="herodraft-hero-155"]',
      );
      await expect(largoButton).toBeVisible({ timeout: 5000 });
      const isAvailable = await largoButton.getAttribute('data-hero-available');
      expect(isAvailable).toBe('true');
      console.log('   Largo button visible and available');

      // Pick Largo
      await currentPicker.pickHero(155);
      console.log('   Largo picked successfully!');

      // Verify Largo is now marked as unavailable (picked)
      await expect(largoButton).toHaveAttribute('data-hero-available', 'false');
      console.log('   Largo correctly marked as unavailable after pick');

      const bexButton = currentPicker.page.locator(
        '[data-testid="herodraft-hero-150"]',
      );
      await expect(bexButton).toBeVisible({ timeout: 5000 });
      await expect(bexButton).toHaveAttribute('data-hero-available', 'true');

      await currentPicker.pickHero(150);
      await expect(bexButton).toHaveAttribute('data-hero-available', 'false');
      console.log('   Bex picked and marked unavailable');
    } finally {
      await browser.close();
    }
  });
});
