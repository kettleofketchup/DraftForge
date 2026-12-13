/**
 * Edit Profile: self-service Steam Friend ID on the Base tab.
 *
 * Each test creates its own user through the staff users API, so no other
 * spec shares the row. The test stack runs with STEAM_ACCOUNT_LOOKUP_ENABLED
 * off, so any in-range Friend ID is accepted.
 */

import type { BrowserContext, Page } from '@playwright/test';
import { expect, loginAdmin, loginAsUser, test } from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { getCsrfToken, postWithCsrf } from '../../fixtures/events';

interface CreatedUser {
  pk: number;
  steam_account_id: number | null;
  steam_account_verified: boolean;
}

function uniqueFriendId(offset: number): number {
  return 3_000_000_000 + ((Date.now() * 10 + offset) % 1_000_000_000);
}

async function createUser(
  context: BrowserContext,
  steamAccountId: number | null,
): Promise<CreatedUser> {
  await loginAdmin(context);
  const suffix = `${Date.now()}-${Math.floor(Math.random() * 1e6)}`;
  const response = await postWithCsrf(context, `${API_URL}/users/`, {
    username: `friend_id_${suffix}`,
    nickname: `Friend ID ${suffix}`,
    ...(steamAccountId !== null ? { steam_account_id: steamAccountId } : {}),
  });
  expect(response.status(), await response.text()).toBe(201);
  const user: CreatedUser = await response.json();
  if (steamAccountId !== null && !user.steam_account_verified) {
    const verify = await postWithCsrf(
      context,
      `${API_URL}/users/${user.pk}/steam-verification/`,
      { verified: true, steam_account_id: steamAccountId },
    );
    expect(verify.ok(), await verify.text()).toBeTruthy();
  }
  return user;
}

async function deleteUser(context: BrowserContext, pk: number): Promise<void> {
  await loginAdmin(context);
  await context.request.delete(`${API_URL}/users/${pk}/`, {
    headers: { 'X-CSRFToken': await getCsrfToken(context) },
  });
}

async function saveProfile(page: Page): Promise<void> {
  await page.getByTestId('edit-user-save').click();
  await expect(page.getByText(/profile updated/i)).toBeVisible({
    timeout: 10_000,
  });
  await expect(page.getByRole('dialog')).toBeHidden({ timeout: 5_000 });
}

test.describe('Edit Profile - Steam Friend ID (@cicd)', () => {
  let createdPk: number | null = null;

  test.afterEach(async ({ context }) => {
    if (createdPk !== null) await deleteUser(context, createdPk);
    createdPk = null;
  });

  test('a user without a Friend ID adds one from /edit-profile', async ({
    context,
    page,
  }) => {
    const user = await createUser(context, null);
    createdPk = user.pk;
    await loginAsUser(context, user.pk);

    await page.goto('/edit-profile');
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible({ timeout: 15_000 });
    const input = dialog.getByTestId('edit-user-friend-id');
    await expect(input).toBeFocused({ timeout: 10_000 });

    const friendId = uniqueFriendId(1);
    await input.fill(String(friendId));
    await saveProfile(page);

    await expect(page.getByTestId('profile-friend-id')).toHaveText(
      String(friendId),
      { timeout: 10_000 },
    );
    await expect(
      page.getByTestId('profile-friend-id-unverified'),
    ).toBeVisible();

    await page.getByTestId('edit-user-btn').click();
    await expect(dialog.getByTestId('edit-user-friend-id-value')).toHaveText(
      String(friendId),
    );
  });

  test('changing a verified Friend ID warns, then saves it unverified', async ({
    context,
    page,
  }) => {
    const original = uniqueFriendId(2);
    const user = await createUser(context, original);
    createdPk = user.pk;
    await loginAsUser(context, user.pk);

    await page.goto('/edit-profile');
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible({ timeout: 15_000 });
    await expect(dialog.getByTestId('edit-user-friend-id-value')).toHaveText(
      String(original),
    );
    await expect(
      dialog.getByTestId('edit-user-friend-id-verified'),
    ).toBeVisible();
    await expect(page.getByTestId('profile-friend-id-unverified')).toHaveCount(
      0,
    );

    await dialog.getByTestId('edit-user-friend-id-change').click();
    await expect(
      dialog.getByTestId('edit-user-friend-id-verified-warning'),
    ).toBeVisible();

    const changed = uniqueFriendId(3);
    await dialog.getByTestId('edit-user-friend-id').fill(String(changed));
    await saveProfile(page);

    await expect(page.getByTestId('profile-friend-id')).toHaveText(
      String(changed),
      { timeout: 10_000 },
    );
    await expect(
      page.getByTestId('profile-friend-id-unverified'),
    ).toBeVisible();

    await page.getByTestId('edit-user-btn').click();
    await expect(dialog.getByTestId('edit-user-friend-id-value')).toHaveText(
      String(changed),
    );
    await expect(
      dialog.getByTestId('edit-user-friend-id-verified'),
    ).toHaveCount(0);
  });
});
