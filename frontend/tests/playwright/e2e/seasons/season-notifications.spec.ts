/**
 * Discord message settings: a league admin's for a season, and a member's mute.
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

const REMINDER = 'notification-season.match_reminder';

test.describe('Season Discord messages (@cicd)', () => {
  let data: TemplatesScenarioData;

  test.beforeEach(async ({ request }) => {
    data = await resetSeasonScenario(request, 'templates');
  });

  test('admin sends match reminders to a channel too', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.admin.pk);
    const manage = `/leagues/${data.league_pk}/seasons/${data.season_pk}/manage`;
    await visitAndWaitForHydration(page, manage);
    const open = page.getByTestId('season-notifications-open');
    const dialog = page.getByTestId('season-notifications-dialog');
    await open.click();
    await dialog.getByTestId(`${REMINDER}-customize`).click();
    await dialog.getByTestId(`${REMINDER}-delivery-both`).click();
    await dialog.getByTestId(`${REMINDER}-channel`).click();
    await page
      .getByTestId(`${REMINDER}-channel-option-${data.channel_id}`)
      .click();
    await dialog.getByTestId(`${REMINDER}-lead-60`).click();
    const sideSpace = await dialog
      .getByTestId(`${REMINDER}-lead-15`)
      .evaluate((button) => {
        const text = document.createRange();
        text.selectNodeContents(button);
        return button.clientWidth - text.getBoundingClientRect().width;
      });
    expect(sideSpace).toBeGreaterThanOrEqual(16);
    await expect(dialog.getByTestId(`${REMINDER}-check`)).toContainText(
      'Permissions verified',
    );
    await dialog.getByTestId('season-notifications-save').click();
    await expect(dialog).toHaveCount(0);

    await visitAndWaitForHydration(page, manage);
    await open.click();
    await expect(dialog.getByTestId(`${REMINDER}-status`)).toHaveText(
      'DM to both rosters and a channel post, 24 hours and 1 hour before',
    );
    await dialog.getByTestId(`${REMINDER}-customize`).click();
    await expect(dialog.getByTestId(`${REMINDER}-delivery-both`)).toBeChecked();
    await expect(dialog.getByTestId(`${REMINDER}-channel`)).toContainText(
      'season-news',
    );
    await expect(dialog.getByTestId(`${REMINDER}-lead-60`)).toHaveAttribute(
      'data-state',
      'on',
    );
  });

  test('the role list scrolls with the mouse wheel', async ({
    page,
    context,
  }) => {
    const roles = Array.from({ length: 25 }, (_, i) => ({
      id: String(900 + i),
      name: `Role ${i}`,
      color: 0,
      position: i,
      mentionable: true,
    }));
    await page.route('**/seasons/discord/roles/**', (route) =>
      route.fulfill({ json: { roles } }),
    );
    await loginAsUser(context, data.users.admin.pk);
    await visitAndWaitForHydration(
      page,
      `/leagues/${data.league_pk}/seasons/${data.season_pk}/manage`,
    );
    await page.getByTestId('season-notifications-open').click();
    const dialog = page.getByTestId('season-notifications-dialog');
    await dialog.getByTestId(`${REMINDER}-customize`).click();
    await dialog.getByTestId(`${REMINDER}-delivery-both`).click();
    await dialog.getByTestId(`${REMINDER}-role`).click();

    const last = page.getByRole('button', { name: '@Role 0', exact: true });
    await expect(last).not.toBeInViewport();
    await page.getByRole('button', { name: '@Role 24', exact: true }).hover();
    await page.mouse.wheel(0, 2000);
    await expect(last).toBeInViewport({ ratio: 1 });
    await last.click();
    await expect(dialog.getByTestId(`${REMINDER}-role`)).toContainText(
      '@Role 0',
    );
  });

  test('a player mutes season updates', async ({ page, context }) => {
    await loginAsUser(context, data.users.player.pk);
    const overview = `/leagues/${data.league_pk}/seasons/${data.season_pk}`;
    await visitAndWaitForHydration(page, overview);
    const toggle = page.getByTestId('my-notifications-toggle');
    await expect(toggle).toBeChecked();
    await toggle.click();
    await expect(toggle).not.toBeChecked();
    // Enabled again once the choice is stored.
    await expect(toggle).toBeEnabled();
    await visitAndWaitForHydration(page, overview);
    await expect(toggle).not.toBeChecked();
  });
});
