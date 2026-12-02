/**
 * After an org-scoped PATCH (returns slim OrgUserSerializer payload),
 * the cached user entry must still expose `username`, `discordId`,
 * `is_staff`, etc. from the prior cache state — i.e., upsert
 * merges scope-divergent payloads instead of replacing the entry.
 *
 * useUserCacheStore.upsert (frontend/app/store/userCacheStore.ts) routes
 * through toUserEntry → pick() which only copies keys present in the
 * incoming payload, so absent keys preserve existing values. This spec
 * pins that property by:
 *   1. Visiting /user/:pk to prime the cache with the FULL UserSerializer
 *      payload (includes username, discordId, is_staff, etc.).
 *   2. Editing the same user from the org page (PATCH returns slim
 *      OrgUserSerializer — no username, no discordId, no is_staff).
 *   3. Returning to /user/:pk and asserting the username still renders.
 *      If upsert clobbered with the slim payload, username would be
 *      undefined and the Profile Details row would not appear.
 */

import {
  expect,
  fillEditField,
  loginAdmin as loginAdminContext,
  openEditModal,
  saveEditModal,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';

const USER_EDIT_ORG_NAME = 'User Edit Org';
// Dedicated user for this spec — see USER_EDIT_USERS in
// backend/tests/data/users.py. Looked up by username so parallel specs
// in edit-user/ don't race on the same record.
const TARGET_USERNAME = 'edit_user_cache';
let orgPk: number;
let targetUserPk: number;

test.describe('User cache merge after org PATCH (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    // The org member list is restricted to members and org staff.
    await loginAdminContext(context);
    const orgs = await (
      await context.request.get(`${API_URL}/organizations/`)
    ).json();
    const orgList = Array.isArray(orgs) ? orgs : (orgs.results ?? []);
    const editOrg = orgList.find(
      (o: { name: string }) => o.name === USER_EDIT_ORG_NAME,
    );
    if (!editOrg) throw new Error(`Org "${USER_EDIT_ORG_NAME}" not found.`);
    orgPk = editOrg.pk;
    const usersResp = await context.request.get(
      `${API_URL}/organizations/${orgPk}/users/`,
    );
    const users = await usersResp.json();
    const target = users.find(
      (u: { username?: string }) => u.username === TARGET_USERNAME,
    );
    if (!target) {
      throw new Error(
        `Target user "${TARGET_USERNAME}" not in User Edit Org. Run just db::populate::all`,
      );
    }
    targetUserPk = target.pk;
    await context.close();
  });

  test.beforeEach(async ({ loginAdmin }) => {
    await loginAdmin();
  });

  test('@cicd profile-page username survives an org-scoped PATCH', async ({
    page,
  }) => {
    // Three document loads plus the edit flow exceed the CI default budget.
    test.slow();

    // 1. Prime the cache with the FULL UserSerializer payload by visiting
    //    the profile page. The Profile Details card renders user.username
    //    in a dedicated row; that row only appears if the cached entry
    //    still has the username field.
    await visitAndWaitForHydration(page, `/user/${targetUserPk}`);
    await expect(
      page.getByText(TARGET_USERNAME, { exact: true }).first(),
    ).toBeVisible({ timeout: 10000 });

    // 2. Switch to the org page and edit the user. The org PATCH endpoint
    //    returns the slim OrgUserSerializer (no username/discordId/is_staff).
    //    If upsert replaced instead of merged, the cached entry would lose
    //    those fields.
    await visitAndWaitForHydration(page, `/organizations/${orgPk}`);
    await page.locator('[data-testid="org-tab-users"]').click();
    await page.getByTestId('org-member-search').fill(TARGET_USERNAME);
    const card = page.locator(`[data-testid="usercard-${TARGET_USERNAME}"]`);
    await expect(card).toBeVisible({ timeout: 10000 });
    await openEditModal(page, card);
    await fillEditField(page, 'nickname', `MergeTest-${Date.now()}`);
    await saveEditModal(page);

    // 3. Return to the profile page. The username must still render —
    //    proving the slim PATCH response merged into the cached entry
    //    rather than replacing it.
    await visitAndWaitForHydration(page, `/user/${targetUserPk}`);
    await expect(
      page.getByText(TARGET_USERNAME, { exact: true }).first(),
    ).toBeVisible({ timeout: 5000 });
  });
});
