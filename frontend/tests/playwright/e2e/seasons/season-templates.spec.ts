/**
 * League admins keep season rules and Discord messages in templates.
 */

import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  resetSeasonScenario,
  type TemplatesScenarioData,
} from '../../fixtures/seasons';

const TEMPLATE_NAME = 'Season E2E Template';
const SAVED_NAME = 'Season E2E Saved Rules';

test.describe('Season templates (@cicd)', () => {
  let data: TemplatesScenarioData;

  test.beforeEach(async ({ request, context }) => {
    data = await resetSeasonScenario(request, 'templates');
    await loginAsUser(context, data.users.admin.pk);
  });

  test('admin creates a template and starts a season from it', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/leagues/${data.league_pk}/seasons`);
    await page.getByTestId('season-templates').click();
    const list = page.getByTestId('season-templates-dialog');
    await expect(
      list.getByTestId(`template-row-${data.template_pk}`),
    ).toContainText('Swiss, 3 rounds, Bo2');

    await list.getByTestId('template-new').click();
    const form = page.getByTestId('template-form-dialog');
    await form.getByTestId('template-form-name').fill(TEMPLATE_NAME);
    await form.getByTestId('template-form-roster_min').fill('4');
    await form.getByTestId('template-form-roster_max').fill('6');
    await form.getByTestId('template-form-match_best_of').click();
    await page.getByTestId('template-form-match_best_of-option-3').click();
    await form.getByTestId('notification-season.roster_added-enabled').click();
    await form.getByTestId('template-form-submit').click();
    await expect(form).toHaveCount(0);

    const row = list
      .getByTestId(/^template-row-\d+$/)
      .filter({ hasText: TEMPLATE_NAME });
    await expect(row).toContainText('Discord messages on, 1 type off');
    await page.keyboard.press('Escape');
    await expect(list).toHaveCount(0);

    await page.getByTestId('season-new').click();
    const season = page.getByTestId('season-form-dialog');
    await expect(season.getByTestId('season-form-template')).toContainText(
      '(default)',
    );
    await season.getByTestId('season-form-template').click();
    await page.getByRole('option', { name: TEMPLATE_NAME }).click();
    await expect(season.getByTestId('season-form-roster_min')).toHaveValue('4');
    await expect(
      season.getByTestId('season-form-notifications-line'),
    ).toContainText(`on, 1 type off (from "${TEMPLATE_NAME}")`);
    await season.getByTestId('season-form-name').fill('Season E2E Templated');
    await season.getByTestId('season-form-submit').click();
    await expect(page).toHaveURL(
      new RegExp(`/leagues/${data.league_pk}/seasons/\\d+/manage$`),
    );

    await page.getByTestId('season-notifications-open').click();
    const messages = page.getByTestId('season-notifications-dialog');
    await expect(
      messages.getByTestId('notification-season.roster_added-status'),
    ).toHaveText('Off');
    await expect(
      messages.getByTestId('notification-season.roster_removed-status'),
    ).toHaveText('DM to the player');
    await page.keyboard.press('Escape');
    await expect(messages).toHaveCount(0);

    await page.getByTestId('season-tab-overview').click();
    await expect(page.getByTestId('season-rules-format')).toContainText('Bo3');
    await expect(page.getByTestId('season-overview')).toContainText(
      '4-6 players',
    );
  });

  test('admin saves a season as a template', async ({ page }) => {
    await visitAndWaitForHydration(
      page,
      `/leagues/${data.league_pk}/seasons/${data.season_pk}/manage`,
    );
    await page.getByTestId('season-save-as-template').click();
    const dialog = page.getByTestId('save-template-dialog');
    await dialog.getByTestId('save-template-name').fill(SAVED_NAME);
    await expect(
      dialog.getByTestId('save-template-notifications'),
    ).toBeChecked();
    await dialog.getByTestId('save-template-submit').click();
    await expect(dialog).toHaveCount(0);

    await visitAndWaitForHydration(page, `/leagues/${data.league_pk}/seasons`);
    await page.getByTestId('season-templates').click();
    const row = page
      .getByTestId('season-templates-dialog')
      .getByTestId(/^template-row-\d+$/)
      .filter({ hasText: SAVED_NAME });
    await expect(row).toContainText('Swiss, 3 rounds, Bo2');
    await expect(row).toContainText('Discord messages on');
  });
});
