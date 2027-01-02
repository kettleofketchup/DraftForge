/**
 * League admin runs a season from creation to the start of the regular season.
 */

import type { Page } from '@playwright/test';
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

async function transition(page: Page, to: string, label: string) {
  await page.getByTestId(`season-transition-${to}`).click();
  await expect(page.getByTestId('season-transition-dialog')).toBeVisible();
  await page.getByTestId('season-transition-confirm').click();
  await expect(page.getByTestId('season-lifecycle-status')).toHaveText(label);
}

test.describe('Season admin lifecycle (@cicd)', () => {
  let data: SeasonScenarioData;

  test.beforeEach(async ({ request, context }) => {
    data = await resetSeasonScenario(request, 'registration');
    await loginAsUser(context, data.users.admin.pk);
  });

  test('admin creates a season and opens its registration', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/leagues/${data.league_pk}/seasons`);
    await page.getByTestId('season-new').click();
    await expect(page.getByTestId('season-form-dialog')).toBeVisible();
    await page.getByTestId('season-form-name').fill('Season E2E Created');
    await page
      .getByTestId('season-form-season_starts_at')
      .fill('2030-01-06T18:00');
    await page.getByTestId('season-form-submit').click();
    await expect(page).toHaveURL(
      new RegExp(`/leagues/${data.league_pk}/seasons/\\d+/manage$`),
    );
    await expect(page.getByTestId('season-lifecycle-status')).toHaveText(
      'Draft',
    );
    await transition(page, 'registration_open', 'Registration open');
  });

  test('admin approves the pending team, closes registration and starts the season', async ({
    page,
  }) => {
    const base = `/leagues/${data.league_pk}/seasons/${data.season_pk}`;
    await visitAndWaitForHydration(page, `${base}/manage`);
    const approvals = page.getByTestId('season-approvals');
    await expect(approvals).toContainText('Season Reg Pending');
    await approvals.getByRole('button', { name: 'Approve' }).click();
    await expect(approvals).toHaveCount(0);

    await transition(page, 'registration_closed', 'Registration closed');
    await transition(page, 'regular_season', 'Regular season');

    await page.getByTestId('season-tab-schedule').click();
    await expect(page).toHaveURL(`${base}/schedule`);
    await expect(page.getByTestId('season-schedule-round-1')).toBeVisible();
    await expect(page.getByTestId('season-schedule')).toContainText(
      'Season Reg Pending',
    );
  });
});
