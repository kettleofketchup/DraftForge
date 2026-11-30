import type { Page } from '@playwright/test';
import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  dsmData,
  dsmJobClick,
  resetDsm,
  type DsmData,
} from '../../fixtures/discord-server-management';

let data: DsmData;
async function teams(page: Page) {
  await visitAndWaitForHydration(page, `/tournament/${data.tournament_pk}`);
  await page.getByTestId('teamsTab').click();
  await expect(page.getByTestId('teamsTabContent')).toBeVisible();
}

test.describe('Discord team voice channels @cicd', () => {
  test.describe.configure({ mode: 'serial' });
  test.beforeAll(async ({ request }) => {
    data = await resetDsm(request);
  });

  test('roster staff creates, moves, returns and removes only DF-created channels', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.staff);
    await teams(page);
    await expect(page.getByTestId('discord-team-channels')).toBeVisible();
    const channels = `/api/discord/tournaments/${data.tournament_pk}/discord-channels/`;
    const created = await dsmJobClick(
      page,
      context,
      'discord-team-channels-create',
      channels,
    );
    expect(created.state).toBe('done');
    await expect(
      page.getByTestId('discord-team-channels-report'),
    ).toContainText('Created 2');
    await expect(page.getByTestId('discord-team-channels')).toContainText(
      '5 slots',
    );
    const moved = await dsmJobClick(
      page,
      context,
      'discord-team-channels-move-teams',
      `${channels}move/`,
    );
    expect(
      moved.moves.filter((m: { outcome: string }) => m.outcome === 'moved'),
    ).toHaveLength(9);
    await expect(
      page.getByTestId('discord-team-channels-report'),
    ).toContainText('Not in voice 1');
    await dsmJobClick(
      page,
      context,
      'discord-team-channels-move-lobby',
      `${channels}move/`,
    );
    await expect(
      page.getByTestId('discord-team-channels-report'),
    ).toContainText('Return to lobby');
    await page.getByTestId('discord-team-channels-remove').click();
    const removed = await dsmJobClick(
      page,
      context,
      'discord-team-channels-remove-confirm',
      channels,
      'DELETE',
    );
    expect(removed.state).toBe('done');
    await expect(
      page.getByTestId('discord-team-channels-report'),
    ).toContainText('Removed 2');
    const writes = (await dsmData(context)).fake_writes;
    const createdWrites = writes.filter(
      (w) => w.method === 'POST' && w.path.endsWith('/channels'),
    );
    expect(createdWrites.map((w) => w.json?.name).sort()).toEqual([
      'DSM Team Alpha',
      'DSM Team Beta',
    ]);
    expect(createdWrites.every((w) => w.json?.user_limit === 5)).toBe(true);
    expect(
      writes.filter(
        (w) =>
          ['DELETE', 'PATCH'].includes(w.method) &&
          data.voice_ids.some((id) => w.path === `/channels/${id}`),
      ),
    ).toEqual([]);
    expect(
      writes.filter(
        (w) => w.method === 'DELETE' && /^\/channels\/\d+$/.test(w.path),
      ),
    ).toHaveLength(2);
  });

  test('event Discord tab creates and removes channels named after EventTeams', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.staff);
    await visitAndWaitForHydration(page, `/events/${data.event_pk}`);
    await page.getByTestId('event-tab-discord').click();
    await expect(page.getByTestId('discord-team-channels')).toBeVisible();
    const channels = `/api/discord/events/${data.event_pk}/discord-channels/`;
    const created = await dsmJobClick(
      page,
      context,
      'discord-team-channels-create',
      channels,
    );
    expect(created.state).toBe('done');
    await expect(
      page.getByTestId('discord-team-channels-report'),
    ).toContainText('Created 2');
    await page.getByTestId('discord-team-channels-remove').click();
    const removed = await dsmJobClick(
      page,
      context,
      'discord-team-channels-remove-confirm',
      channels,
      'DELETE',
    );
    expect(removed.state).toBe('done');
    await expect(
      page.getByTestId('discord-team-channels-report'),
    ).toContainText('Removed 2');
    const writes = (await dsmData(context)).fake_writes;
    expect(
      writes
        .filter((w) => w.method === 'POST' && w.path.endsWith('/channels'))
        .map((w) => w.json?.name),
    ).toEqual(expect.arrayContaining(['DSM Event Alpha', 'DSM Event Beta']));
  });

  test('member, league staff and non-roster site admin cannot see the panel', async ({
    page,
    context,
  }) => {
    for (const role of ['member', 'league_staff', 'site_admin'] as const) {
      await loginAsUser(context, data.users[role]);
      await teams(page);
      await expect(page.getByTestId('discord-team-channels')).toHaveCount(0);
    }
  });
});
