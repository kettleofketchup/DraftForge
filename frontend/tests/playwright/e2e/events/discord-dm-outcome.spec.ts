import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { resetDiscordPermissions } from '../../fixtures/discord-permissions';

test.describe('Discord DM outcomes @cicd', () => {
  test('staff see a refused DM as failed, with the reason', async ({
    context,
    page,
  }) => {
    const data = await resetDiscordPermissions(context);
    await loginAsUser(context, data.staff_pk);
    const eventId = data.posted_event_pk;
    await page.route(`**/api/events/${eventId}/discord/`, async (route) => {
      const response = await route.fetch();
      const state = await response.json();
      const dm = {
        dm_type: 1,
        dm_type_display: 'Signup Reminder',
        avatar: null,
        discord_user_id: '123456789012345678',
        can_send: true,
        message_id: null,
        sent_at: null,
        delivered: false,
        created_at: '2026-12-30T02:36:03Z',
      };
      state.dms = [
        {
          ...dm,
          id: 1,
          username: 'refused_player',
          nickname: 'Refused Player',
          status: 'failed',
          error_code: 50278,
        },
        {
          ...dm,
          id: 2,
          username: 'waiting_player',
          nickname: 'Waiting Player',
          status: 'pending',
          error_code: null,
        },
      ];
      await route.fulfill({ response, json: state });
    });

    await visitAndWaitForHydration(page, `/events/${eventId}`);
    await page.getByTestId('event-tab-discord').click();
    await page.getByTestId('discord-subtab-dms').click();

    await expect(page.getByTestId('discord-dm-outcome-failed')).toHaveText(
      'Failed',
    );
    await expect(page.getByTestId('discord-dm-outcome-pending')).toHaveText(
      'Pending',
    );

    await page.getByTitle('View DM details').first().click();
    const details = page.getByTestId('discord-log-detail-modal');
    await expect(details).toContainText(
      'Member shares no Discord server with the bot',
    );
    await page.keyboard.press('Escape');

    await page.getByTestId('discord-subtab-activity').click();
    await expect(page.getByTestId('discord-log-entry--1')).toContainText(
      'Member shares no Discord server with the bot',
    );
    await expect(page.getByTestId('discord-log-entry--2')).toContainText(
      'Pending delivery',
    );
  });
});
