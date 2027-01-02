/**
 * League Seasons tab and the read-only season page, as an anonymous viewer.
 */

import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  resetSeasonScenario,
  type SeasonScenarioData,
} from '../../fixtures/seasons';

const SEASON_TABS = [
  'overview',
  'teams',
  'schedule',
  'standings',
  'playoffs',
] as const;

const ACTION_NAMES =
  /new season|register|manage|report|propose|confirm|approve|reject|withdraw|generate/i;

test.describe('League seasons tab (@cicd)', () => {
  let data: SeasonScenarioData;

  test.beforeEach(async ({ request }) => {
    data = await resetSeasonScenario(request, 'regular');
  });

  test('is hidden on a league with seasons disabled', async ({ page }) => {
    await visitAndWaitForHydration(page, `/leagues/${data.disabled_league_pk}`);
    await expect(page.getByTestId('league-tab-info')).toBeVisible();
    await expect(page.getByTestId('league-tab-seasons')).toHaveCount(0);
  });

  test('lists the seasons of an enabled league', async ({ page }) => {
    await visitAndWaitForHydration(page, `/leagues/${data.league_pk}`);
    await page.getByTestId('league-tab-seasons').click();
    await expect(page).toHaveURL(
      new RegExp(`/leagues/${data.league_pk}/seasons$`),
    );
    const row = page.getByTestId(`season-row-${data.season_pk}`);
    await expect(row).toBeVisible();
    await expect(
      page.getByTestId(`season-row-status-${data.season_pk}`),
    ).toHaveText('Regular season');
    await expect(
      page
        .getByTestId('seasons-tab')
        .getByRole('button', { name: ACTION_NAMES }),
    ).toHaveCount(0);
    await page.getByTestId(`season-row-view-${data.season_pk}`).click();
    await expect(page.getByTestId('season-page')).toBeVisible();
  });

  test('renders every season tab with no action controls', async ({ page }) => {
    const base = `/leagues/${data.league_pk}/seasons/${data.season_pk}`;
    await visitAndWaitForHydration(page, base);
    await expect(page.getByTestId('season-status')).toHaveText(
      'Regular season',
    );
    const panels: Record<(typeof SEASON_TABS)[number], string> = {
      overview: 'season-overview',
      teams: 'season-team-table',
      schedule: 'season-schedule',
      standings: 'season-standings',
      playoffs: 'season-playoffs-empty',
    };
    for (const tab of SEASON_TABS) {
      await page.getByTestId(`season-tab-${tab}`).click();
      if (tab !== 'overview') await expect(page).toHaveURL(`${base}/${tab}`);
      await expect(page.getByTestId(panels[tab])).toBeVisible();
      await expect(
        page.getByTestId('season-page').getByRole('button', {
          name: ACTION_NAMES,
        }),
      ).toHaveCount(0);
    }
    await page.getByTestId('season-tab-schedule').click();
    await expect(page.getByTestId('season-schedule-round-2')).toBeVisible();
  });

  test('an admin enables seasons in Edit League and the tab appears', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.admin.pk);
    await visitAndWaitForHydration(page, `/leagues/${data.disabled_league_pk}`);
    await expect(page.getByTestId('league-tab-seasons')).toHaveCount(0);
    await page.getByTestId('edit-league-button').click();
    await expect(page.getByTestId('edit-league-modal')).toBeVisible();
    const toggle = page.getByTestId('league-seasons-enabled');
    await expect(toggle).toHaveAttribute('aria-checked', 'false');
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-checked', 'true');
    await expect(page.getByTestId('league-tab-seasons')).toBeVisible();
  });
});
