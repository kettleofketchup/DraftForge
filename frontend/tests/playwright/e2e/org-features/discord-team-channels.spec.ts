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
  dsmScenario,
  resetDsm,
  type DsmData,
  type DsmWrite,
} from '../../fixtures/discord-server-management';

let data: DsmData;
const roleWrites = (writes: DsmWrite[]) =>
  writes.filter((w) => w.path.includes('/roles') && w.method !== 'GET');
async function discordTab(page: Page) {
  await visitAndWaitForHydration(page, `/tournament/${data.tournament_pk}`);
  await page.getByTestId('discordTab').click();
  await expect(page).toHaveURL(/\/tournament\/\d+\/discord$/);
  await expect(page.getByTestId('discordTabContent')).toBeVisible();
}
async function viewerAccessLoaded(page: Page, path: string) {
  const viewer = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/api/tournaments/${data.tournament_pk}/viewer/`) &&
      r.ok(),
  );
  await visitAndWaitForHydration(page, path);
  await viewer;
}

test.describe('Discord team voice channels @cicd', () => {
  test.describe.configure({ mode: 'serial' });
  test.beforeEach(async ({ request }) => {
    data = await resetDsm(request);
  });

  test('roster staff creates, moves, returns and removes only DF-created channels', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.staff);
    await discordTab(page);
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
    await page.getByTestId('discord-team-channels-report-players').click();
    await expect(
      page.getByTestId(
        `discord-team-channels-report-user-${moved.moves.find((m: { outcome: string }) => m.outcome === 'not_in_voice').user_pk}`,
      ),
    ).toContainText('Not in voice');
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
    expect(roleWrites(writes)).toEqual([]);
  });

  test('roster staff keeps the Discord tab on direct load and reload', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.staff);
    const path = `/tournament/${data.tournament_pk}/discord`;
    const viewerLoaded = () =>
      page.waitForResponse(
        (r) =>
          r.url().endsWith(`/api/tournaments/${data.tournament_pk}/viewer/`) &&
          r.ok(),
      );
    for (const load of [() => page.goto(path), () => page.reload()]) {
      const viewer = viewerLoaded();
      await load();
      await viewer;
      await expect(page.getByTestId('discordTabContent')).toBeVisible();
      await expect(page.getByTestId('discord-team-channels')).toBeVisible();
      await expect(page.getByTestId('discordTab')).toBeVisible();
      await expect(page).toHaveURL(/\/tournament\/\d+\/discord$/);
    }
  });

  test('private voice channels stay excluded and those players are skipped', async ({
    page,
    context,
  }) => {
    await dsmScenario(context, 'private_child');
    await loginAsUser(context, data.users.admin);
    await discordTab(page);
    const channels = `/api/discord/tournaments/${data.tournament_pk}/discord-channels/`;
    await dsmJobClick(page, context, 'discord-team-channels-create', channels);
    const moved = await dsmJobClick(
      page,
      context,
      'discord-team-channels-move-teams',
      `${channels}move/`,
    );
    expect(
      moved.moves.filter(
        (m: { outcome: string }) => m.outcome === 'outside_category',
      ),
    ).toHaveLength(4);
    await expect(
      page.getByTestId('discord-team-channels-report'),
    ).toContainText('Outside category 4');
    expect(
      (await dsmData(context)).fake_writes.filter(
        (w) =>
          w.method === 'PATCH' && w.path === `/channels/${data.voice_ids[1]}`,
      ),
    ).toEqual([]);
  });

  test('an admin can create an optional lobby when none is configured', async ({
    page,
    context,
  }) => {
    await dsmScenario(context, 'no_lobby');
    await loginAsUser(context, data.users.admin);
    await discordTab(page);
    await expect(
      page.getByTestId('discord-team-channels-move-lobby'),
    ).toBeDisabled();
    await page.getByTestId('discord-team-channels-lobby-checkbox').click();
    const channels = `/api/discord/tournaments/${data.tournament_pk}/discord-channels/`;
    const created = await dsmJobClick(
      page,
      context,
      'discord-team-channels-create',
      channels,
    );
    expect(created.state).toBe('done');
    expect(created.channels).toHaveLength(3);
    expect(
      created.channels.filter(
        (c: { kind: string }) => c.kind === 'lobby_voice',
      ),
    ).toHaveLength(1);
    await expect(
      page.getByTestId('discord-team-channels-move-lobby'),
    ).toBeEnabled();
    expect(roleWrites((await dsmData(context)).fake_writes)).toEqual([]);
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

  for (const role of ['member', 'league_staff', 'site_admin'] as const) {
    test(`${role} gets no Discord tab, no panel and no writes`, async ({
      page,
      context,
    }) => {
      await loginAsUser(context, data.users[role]);
      await viewerAccessLoaded(page, `/tournament/${data.tournament_pk}`);
      await expect(page.getByTestId('bracketTab')).toBeVisible();
      await expect(page.getByTestId('discordTab')).toHaveCount(0);
      await expect(page.getByTestId('discord-team-channels')).toHaveCount(0);
      await viewerAccessLoaded(
        page,
        `/tournament/${data.tournament_pk}/discord`,
      );
      await expect(page).toHaveURL(/\/tournament\/\d+\/players$/);
      await expect(page.getByTestId('playersTabContent')).toBeVisible();
      await expect(page.getByTestId('discordTabContent')).toHaveCount(0);
      await expect(page.getByTestId('discord-team-channels')).toHaveCount(0);
      await visitAndWaitForHydration(page, `/events/${data.event_pk}`);
      await expect(page.getByTestId('discord-team-channels')).toHaveCount(0);
      expect((await dsmData(context)).fake_writes).toEqual([]);
    });
  }
});
