import type { BrowserContext, Page } from '@playwright/test';

import {
  expect,
  loginOrgFeatures,
  orgFeaturesApi,
  resetOrgFeatures,
  test,
  visitAndWaitForHydration,
  type OrgFeaturesTestData,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  observeMembership,
  repairMembership,
} from '../../fixtures/org-features';

type MemberRow = { pk: number; orgUserPk: number };

async function members(
  context: BrowserContext,
  orgId: number,
): Promise<MemberRow[]> {
  return orgFeaturesApi(context, 'GET', `/organizations/${orgId}/users/`);
}

async function openPanel(page: Page, orgId: number): Promise<void> {
  await page.route('**/api/discord/organizations/*/bot-status/', (route) =>
    route.fulfill({
      json: { has_bot: true, reason: null, guild_name: 'Synthetic sync guild' },
    }),
  );
  await visitAndWaitForHydration(
    page,
    `/organizations/${orgId}?settings=discord`,
  );
  await expect(page.getByTestId('membership-sync-panel')).toBeVisible();
}

async function toggle(page: Page, enabled: boolean): Promise<void> {
  await page.getByTestId('membership-sync-toggle').click();
  await expect(page.getByTestId('membership-sync-confirm')).toBeVisible();
  await page.getByTestId('membership-sync-confirm').click();
  await expect(page.getByTestId('membership-sync-toggle')).toHaveAttribute(
    'aria-checked',
    String(enabled),
  );
}

test.describe('Live Discord membership sync @cicd', () => {
  let data: OrgFeaturesTestData;
  let orgId: number;

  test.beforeEach(async ({ request, context }) => {
    data = await resetOrgFeatures(request);
    expect(data.membership_sync).toBeDefined();
    orgId = data.orgs.features.pk;
    await loginOrgFeatures(context, 'admin');
    await orgFeaturesApi(context, 'PATCH', `/organizations/${orgId}/`, {
      discord_server_id: data.membership_sync.guild_id,
    });
  });

  test.afterEach(async ({ request }) => {
    await resetOrgFeatures(request);
  });

  test('admin confirms enable, reloads and disables without restoring departures', async ({
    page,
    context,
  }) => {
    await openPanel(page, orgId);
    await toggle(page, true);
    await page.reload();
    await expect(page.getByTestId('membership-sync-toggle')).toHaveAttribute(
      'aria-checked',
      'true',
    );
    const user = data.membership_sync.users.member;
    expect(
      (
        await observeMembership(page, {
          orgId,
          discordId: user.discord_id!,
          state: 'absent',
        })
      ).applied,
    ).toBe(1);
    await toggle(page, false);
    await page.reload();
    await expect(page.getByTestId('membership-sync-toggle')).toHaveAttribute(
      'aria-checked',
      'false',
    );
    expect(
      (await members(context, orgId)).some((row) => row.pk === user.pk),
    ).toBe(false);
  });

  test('queued reconciliation completes and a manual repair refreshes its summary', async ({
    page,
  }) => {
    await openPanel(page, orgId);
    await toggle(page, true);
    await expect(page.getByTestId('membership-sync-status')).toHaveText(
      'Syncing members…',
    );
    await repairMembership(page);
    await page.reload();
    await expect(page.getByTestId('membership-sync-status')).toContainText(
      'Healthy',
    );
    const queued = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' &&
        response.url().endsWith('/discord-membership-sync/reconcile/'),
    );
    await page.getByTestId('membership-sync-reconcile').click();
    expect((await queued).status()).toBe(202);
    await expect(page.getByTestId('membership-sync-reconcile')).toBeDisabled();
    await expect(page.getByTestId('membership-sync-status')).toContainText(
      'Repair queued',
    );
    await repairMembership(page);
    await page.reload();
    await expect(page.getByTestId('membership-sync-status')).toContainText(
      'Healthy',
    );
    await expect(page.getByTestId('membership-sync-summary')).toContainText(
      '0 removed',
    );
  });

  test('guild switch rejects and counts an old-generation observation', async ({
    page,
    context,
  }) => {
    await openPanel(page, orgId);
    await toggle(page, true);
    const user = data.membership_sync.users.member;
    const claim = await observeMembership(page, {
      orgId,
      discordId: user.discord_id!,
      state: 'absent',
      defer: true,
    });
    expect(claim.token).toBeTruthy();
    await orgFeaturesApi(context, 'PATCH', `/organizations/${orgId}/`, {
      discord_server_id: data.membership_sync.alternate_guild_id,
    });
    const result = await observeMembership(page, {
      orgId,
      discordId: user.discord_id!,
      state: 'absent',
      token: claim.token,
    });
    expect(result.stale).toBe(1);
    expect(
      (await members(context, orgId)).some((row) => row.pk === user.pk),
    ).toBe(true);
  });

  test('owner and admin are protected and an unlinked profile remains', async ({
    page,
    context,
  }) => {
    await openPanel(page, orgId);
    await toggle(page, true);
    for (const role of ['owner', 'admin'] as const) {
      const user = data.membership_sync.users[role];
      expect(
        (
          await observeMembership(page, {
            orgId,
            discordId: user.discord_id!,
            state: 'absent',
          })
        ).protected,
      ).toBe(1);
    }
    const rows = await members(context, orgId);
    for (const role of ['owner', 'admin', 'unlinked'] as const) {
      expect(
        rows.some((row) => row.pk === data.membership_sync.users[role].pk),
      ).toBe(true);
    }
  });

  test('departure updates list and count, preserves history, and rejoin keeps its row', async ({
    page,
    context,
  }) => {
    await openPanel(page, orgId);
    await toggle(page, true);
    const user = data.membership_sync.users.member;
    const before = await members(context, orgId);
    const beforeOrg = await orgFeaturesApi<{ users_count: number }>(
      context,
      'GET',
      `/organizations/${orgId}/`,
    );
    expect(before.find((row) => row.pk === user.pk)?.orgUserPk).toBe(
      user.org_user_pk,
    );
    await observeMembership(page, {
      orgId,
      discordId: user.discord_id!,
      state: 'absent',
    });
    const after = await members(context, orgId);
    expect(after).toHaveLength(before.length - 1);
    expect(after.some((row) => row.pk === user.pk)).toBe(false);
    const afterOrg = await orgFeaturesApi<{ users_count: number }>(
      context,
      'GET',
      `/organizations/${orgId}/`,
    );
    expect(afterOrg.users_count).toBe(beforeOrg.users_count - 1);
    await observeMembership(page, {
      orgId,
      discordId: user.discord_id!,
      state: 'present',
    });
    expect(
      (await members(context, orgId)).find((row) => row.pk === user.pk)
        ?.orgUserPk,
    ).toBe(user.org_user_pk);
    await observeMembership(page, {
      orgId,
      discordId: user.discord_id!,
      state: 'absent',
    });
    const tournament = await orgFeaturesApi<{
      name: string;
      users: number[];
    }>(context, 'GET', `/tournaments/${data.tournaments[0].pk}/`);
    expect(tournament.name).toBe(data.tournaments[0].name);
    expect(tournament.users).toContain(user.pk);
    expect(
      (await members(context, orgId)).some((row) => row.pk === user.pk),
    ).toBe(false);
  });

  test('departed staff loses scoped access and cannot open settings', async ({
    page,
    context,
  }) => {
    await openPanel(page, orgId);
    await toggle(page, true);
    const user = data.membership_sync.users.staff;
    await observeMembership(page, {
      orgId,
      discordId: user.discord_id!,
      state: 'absent',
    });
    await loginOrgFeatures(context, 'sync_staff');
    await visitAndWaitForHydration(
      page,
      `/organizations/${orgId}?settings=discord`,
    );
    await expect(page.getByTestId('org-settings-button')).toHaveCount(0);
    await expect(page.getByTestId('membership-sync-panel')).toHaveCount(0);
    const response = await context.request.get(
      `${API_URL}/organizations/${orgId}/discord-membership-sync/`,
    );
    expect(response.status()).toBe(403);
    const org = await orgFeaturesApi<{ staff: { pk: number }[] }>(
      context,
      'GET',
      `/organizations/${orgId}/`,
    );
    expect(org.staff.some((row) => row.pk === user.pk)).toBe(false);
    await loginOrgFeatures(context, 'admin');
    const promoters = await orgFeaturesApi<{ pk: number }[]>(
      context,
      'GET',
      `/organizations/${orgId}/promoters/`,
    );
    expect(promoters.some((row) => row.pk === user.pk)).toBe(false);
  });

  test('ordinary org staff never sees the sync panel', async ({
    page,
    context,
  }) => {
    await loginOrgFeatures(context, 'staff');
    await visitAndWaitForHydration(
      page,
      `/organizations/${orgId}?settings=discord`,
    );
    await expect(page.getByTestId('membership-sync-panel')).toHaveCount(0);
  });

  test('mobile controls fit a 375px viewport without horizontal overflow', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await openPanel(page, orgId);
    await toggle(page, true);
    const panel = page.getByTestId('membership-sync-panel');
    const box = await panel.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(375);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
    expect(
      await page
        .getByTestId('membership-sync-reconcile')
        .evaluate((el) => getComputedStyle(el.parentElement!).flexDirection),
    ).toBe('column');
  });
});
