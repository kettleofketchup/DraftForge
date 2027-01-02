/**
 * The playoff bracket: it renders, staff enter a semifinal result and the
 * winner moves into the final.
 */

import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  resetSeasonScenario,
  seasonRoundMatches,
  type SeasonScenarioData,
} from '../../fixtures/seasons';

test.describe('Season playoffs (@cicd)', () => {
  let data: SeasonScenarioData;

  test.beforeEach(async ({ request }) => {
    data = await resetSeasonScenario(request, 'playoffs');
  });

  test('staff enter a semifinal result and the winner advances', async ({
    page,
    context,
    request,
  }) => {
    const [semi] = await seasonRoundMatches(
      request,
      data.season_pk,
      'playoff',
      1,
    );
    const [final] = await seasonRoundMatches(
      request,
      data.season_pk,
      'playoff',
      2,
    );
    await loginAsUser(context, data.users.staff.pk);
    await visitAndWaitForHydration(
      page,
      `/leagues/${data.league_pk}/seasons/${data.season_pk}/playoffs`,
    );
    await expect(page.getByTestId('season-playoffs')).toBeVisible();
    await expect(page.getByTestId('season-playoffs-round-1')).toContainText(
      'Semifinals',
    );
    await expect(page.getByTestId('season-playoffs-round-2')).toContainText(
      'Final',
    );
    await expect(page.getByTestId(`season-match-${final.pk}`)).toContainText(
      'TBD',
    );

    await page.getByTestId(`season-match-result-${semi.pk}`).click();
    const dialog = page.getByTestId('season-staff-result-dialog');
    await expect(dialog).toBeVisible();
    await expect(page.getByTestId('season-staff-result-outcome')).toHaveCount(
      0,
    );
    await page.getByTestId('season-staff-result-game-1-a').click();
    await page.getByTestId('season-staff-result-game-2-a').click();
    await page.getByTestId('season-staff-result-submit').click();

    await expect(page.getByTestId(`season-match-status-${semi.pk}`)).toHaveText(
      'Completed',
    );
    await expect(page.getByTestId(`season-match-${final.pk}`)).toContainText(
      semi.team_a!.name,
    );
  });
});
