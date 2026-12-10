import type { Page } from '@playwright/test';
import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  dsmData,
  dsmScenario,
  mockDsmBotStatus,
  resetDsm,
  runDsmPending,
  type DsmData,
} from '../../fixtures/discord-server-management';
import { patchWithCsrf } from '../../fixtures/events';

let data: DsmData;

async function openSettings(page: Page) {
  await visitAndWaitForHydration(
    page,
    `/organizations/${data.org_pk}?settings=discord-server-management`,
  );
  await expect(
    page.getByTestId('org-settings-server-management'),
  ).toBeVisible();
}

async function save(page: Page) {
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/organizations/${data.org_pk}/server-management/`) &&
      r.request().method() === 'PATCH',
  );
  await page.getByTestId('org-settings-save').click();
  const result = await response;
  expect(result.status(), await result.text()).toBe(200);
  return result;
}

test.describe('Discord server management @cicd', () => {
  test.describe.configure({ mode: 'serial' });
  test.beforeAll(async ({ request }) => {
    data = await resetDsm(request, false);
  });
  test.beforeEach(async ({ context, page, request }) => {
    data = await resetDsm(request, true);
    await loginAsUser(context, data.users.admin);
    await mockDsmBotStatus(page, data.org_pk);
  });

  test('admin enables, saves category permissions and reconciles roster roles', async ({
    page,
    context,
  }) => {
    await resetDsm(context.request, false);
    await openSettings(page);
    await expect(page.getByTestId('org-dsm-role-admin-name')).toHaveValue(
      'DF Admin',
    );
    await expect(page.getByTestId('org-dsm-categories')).toContainText(
      'Tournament Category',
    );
    await page.getByTestId('org-dsm-enable').click();
    const enabled = await save(page);
    expect(enabled.request().postDataJSON().enabled).toBe(true);
    await runDsmPending(context, { org_sync: true });
    await openSettings(page);
    const toggle = page.getByTestId('org-dsm-perm-staff-MUTE_MEMBERS');
    await expect(toggle).toHaveAttribute('aria-checked', 'true');
    await toggle.click();
    await page.getByTestId('org-dsm-perm-admin-MANAGE_ROLES').click();
    const patched = await save(page);
    expect(patched.request().postDataJSON().staff_permissions).not.toContain(
      'MUTE_MEMBERS',
    );
    expect(patched.request().postDataJSON().admin_permissions).not.toContain(
      'MANAGE_ROLES',
    );
    await runDsmPending(context, { org_sync: true });
    await openSettings(page);
    const sync = page.waitForResponse(
      (r) =>
        r.url().endsWith('/server-management/sync/') &&
        r.request().method() === 'POST',
    );
    await page.getByTestId('org-dsm-sync-now').click();
    expect((await sync).status()).toBe(202);
    await runDsmPending(context, { org_sync: true });
    await expect(page.getByTestId('org-dsm-sync-status')).toHaveAttribute(
      'data-state',
      'ok',
    );
    const writes = (await dsmData(context)).fake_writes;
    expect(
      writes.some(
        (w) =>
          w.method === 'PUT' &&
          w.path.includes('/members/') &&
          w.path.includes('/roles/'),
      ),
    ).toBe(true);
    expect(
      writes.some(
        (w) =>
          w.method === 'PUT' &&
          w.path.includes(`/channels/${data.category_id}/permissions/`),
      ),
    ).toBe(true);
  });

  test('missing permissions offer the management install tier', async ({
    context,
    page,
  }) => {
    await dsmScenario(context, 'missing_manage_roles');
    await page.route(
      `**/api/discord/organizations/${data.org_pk}/install-link/**`,
      (route) => {
        expect(new URL(route.request().url()).searchParams.get('tier')).toBe(
          'server_management',
        );
        return route.fulfill({
          json: {
            url: 'https://discord.com/oauth2/authorize?client_id=1&scope=bot%20applications.commands&permissions=301010000',
          },
        });
      },
    );
    await page.route('https://discord.com/**', (route) =>
      route.fulfill({
        contentType: 'text/html',
        body: '<html><body>Discord authorization stub</body></html>',
      }),
    );
    await openSettings(page);
    await page.getByTestId('org-dsm-upgrade').click();
    await expect(page).toHaveURL(/discord\.com\/oauth2\/authorize/);
    expect(new URL(page.url()).searchParams.get('permissions')).toBe(
      '301010000',
    );
  });

  test('role hierarchy gives a drag instruction with role names', async ({
    context,
    page,
  }) => {
    await dsmScenario(context, 'role_above_bot');
    await openSettings(page);
    await expect(page.getByTestId('org-dsm-hierarchy-warning')).toContainText(
      'Drag DraftForge Bot above DF Admin',
    );
  });

  test('adopts an existing role only after clear-permissions confirmation', async ({
    context,
    page,
  }) => {
    await dsmScenario(context, 'adoptable_role_with_permissions');
    await openSettings(page);
    await page.getByTestId('org-dsm-role-staff-replace').click();
    await page.getByTestId('org-dsm-role-staff-use-existing').click();
    const picker = page.getByTestId('org-dsm-adopt-staff');
    await expect(picker).toContainText('Tournament Helpers');
    await picker.getByTestId('org-dsm-adopt-role-900000000000000088').click();
    await expect(page.getByTestId('org-dsm-adopt-clear-bits')).toContainText(
      'Move Members',
    );
    const response = page.waitForResponse(
      (r) =>
        r.url().endsWith('/server-management/roles/') &&
        r.request().postDataJSON()?.confirm === true,
    );
    await page.getByTestId('org-dsm-adopt-confirm').click();
    expect((await response).status()).toBe(201);
    const writes = (await dsmData(context)).fake_writes;
    expect(
      writes.some(
        (w) =>
          w.method === 'PATCH' &&
          w.path.includes('/roles/') &&
          w.json?.permissions === '0',
      ),
    ).toBe(true);
  });

  test('org staff opens settings from the header and lands on read-only management', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.staff);
    await visitAndWaitForHydration(page, `/organizations/${data.org_pk}`);
    await page.getByTestId('org-settings-button').click();
    await expect(
      page.getByTestId('org-settings-server-management'),
    ).toBeVisible();
    await expect(page.getByTestId('org-dsm-read-only')).toBeVisible();
    await expect(page.getByTestId('org-dsm-enable')).toBeDisabled();
    await expect(page.getByTestId('org-dsm-role-admin-name')).toBeDisabled();
    await expect(page.getByTestId('org-dsm-sync-now')).toHaveCount(0);
  });

  test('org member cannot open server management', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.member);
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.org_pk}?settings=discord-server-management`,
    );
    await expect(page.getByTestId('org-settings-button')).toHaveCount(0);
    await expect(page.getByTestId('org-settings-modal')).toHaveCount(0);
  });
  test('owner renames roles and disables management with explicit consent', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.owner);
    await openSettings(page);
    await page.getByTestId('org-dsm-role-admin-name').fill('Competition Admin');
    await save(page);
    await expect(page.getByTestId('org-dsm-role-admin-name')).toHaveValue(
      'Competition Admin',
    );
    await page.getByTestId('org-dsm-enable').click();
    await expect(page.getByTestId('org-dsm-disable-dialog')).toContainText(
      'remove DF Admin and DF Staff from everyone',
    );
    await page.getByTestId('org-dsm-disable-confirm').click();
    const result = await save(page);
    expect(result.request().postDataJSON()).toEqual({ enabled: false });
  });

  test('non-roster site admin can diagnose but cannot mutate', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.site_admin);
    await openSettings(page);
    await expect(page.getByTestId('org-dsm-read-only')).toBeVisible();
    await expect(page.getByTestId('org-dsm-role-admin-name')).toBeDisabled();
    await expect(page.getByTestId('org-dsm-enable')).toBeDisabled();
    await expect(page.getByTestId('org-dsm-sync-now')).toHaveCount(0);
    const response = await patchWithCsrf(
      context,
      `${API_URL}/discord/organizations/${data.org_pk}/server-management/`,
      { enabled: false },
    );
    expect(response.status()).toBe(403);
  });

  test('league-only staff cannot open server management', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.users.league_staff);
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.org_pk}?settings=discord-server-management`,
    );
    await expect(page.getByTestId('org-settings-button')).toHaveCount(0);
    await expect(page.getByTestId('org-settings-modal')).toHaveCount(0);
  });
  test('private children stay excluded until the named include confirmation', async ({
    page,
    context,
  }) => {
    await dsmScenario(context, 'private_child');
    await openSettings(page);
    const channelId = data.voice_ids[1];
    const include = page.getByTestId(`org-dsm-include-${channelId}`);
    await expect(include).toBeVisible();
    await include.click();
    await expect(page.getByTestId('org-dsm-include-dialog')).toContainText(
      'Settings Voice 2',
    );
    const response = page.waitForResponse(
      (r) => r.url().endsWith('/include/') && r.request().method() === 'POST',
    );
    await page.getByTestId('org-dsm-include-confirm').click();
    expect((await response).status()).toBe(200);
    await expect(include).toHaveCount(0);
  });
});
