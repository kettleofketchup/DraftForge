/**
 * Captain registration, admin approval, and members leaving a team.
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

const TEAM_NAME = 'Season Reg E2E Team';

test.describe('Season registration (@cicd)', () => {
  let data: SeasonScenarioData;

  test.beforeEach(async ({ request }) => {
    data = await resetSeasonScenario(request, 'registration');
  });

  test('a captain registers with a member and an admin approves the team', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.freeCaptain.pk);
    await visitAndWaitForHydration(page, `/leagues/${data.league_pk}/seasons`);
    await page.getByTestId(`season-row-register-${data.season_pk}`).click();

    const dialog = page.getByTestId('season-register-dialog');
    await expect(dialog).toBeVisible();
    await expect(page.getByTestId('season-register-captain')).toContainText(
      'Captain',
    );
    await page.getByTestId('season-register-name').fill(TEAM_NAME);
    const member = data.users.member;
    await page
      .getByTestId('season-register-picker-input')
      .fill(member.username);
    await page
      .getByTestId(`season-register-picker-option-${member.pk}`)
      .click();
    await expect(
      page.getByTestId(`season-register-member-${member.pk}`),
    ).toBeVisible();
    await expect(page.getByTestId('season-register-count')).toContainText(
      '2 of 2-3',
    );
    await page.getByTestId('season-register-submit').click();

    const base = `/leagues/${data.league_pk}/seasons/${data.season_pk}`;
    await expect(page).toHaveURL(new RegExp(`${base}$`));
    const card = page.getByTestId('season-viewer-team');
    await expect(card).toContainText(TEAM_NAME);
    await expect(card).toContainText('Pending');
    await expect(page.getByTestId('season-roster-editor')).toBeVisible();

    await loginAsUser(context, data.users.admin.pk);
    await visitAndWaitForHydration(page, `${base}/manage`);
    const approvals = page.getByTestId('season-approvals');
    const row = approvals.getByRole('row', { name: new RegExp(TEAM_NAME) });
    await row.getByRole('button', { name: 'Approve' }).click();
    await expect(
      approvals.getByRole('row', { name: new RegExp(TEAM_NAME) }),
    ).toHaveCount(0);

    await page.getByTestId('season-tab-teams').click();
    await expect(
      page.getByRole('row', { name: new RegExp(TEAM_NAME) }),
    ).toContainText('Approved');
  });

  test('an outsider sees no Register team control', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.outsider.pk);
    await visitAndWaitForHydration(page, `/leagues/${data.league_pk}/seasons`);
    await expect(
      page.getByTestId(`season-row-${data.season_pk}`),
    ).toBeVisible();
    await expect(
      page.getByTestId(`season-row-register-${data.season_pk}`),
    ).toHaveCount(0);
    await visitAndWaitForHydration(
      page,
      `/leagues/${data.league_pk}/seasons/${data.season_pk}`,
    );
    await expect(page.getByTestId('season-overview')).toBeVisible();
    await expect(page.getByTestId('season-register-team')).toHaveCount(0);
  });

  test('a member leaves their pending team', async ({ page, context }) => {
    await loginAsUser(context, data.users.pendingMember.pk);
    await visitAndWaitForHydration(
      page,
      `/leagues/${data.league_pk}/seasons/${data.season_pk}`,
    );
    const card = page.getByTestId('season-viewer-team');
    await expect(card).toContainText('Season Reg Pending');
    await page.getByTestId('season-team-leave').click();
    await expect(page.getByTestId('season-team-leave-dialog')).toBeVisible();
    await page.getByTestId('season-team-leave-confirm').click();
    await expect(card).toHaveCount(0);
  });
});
