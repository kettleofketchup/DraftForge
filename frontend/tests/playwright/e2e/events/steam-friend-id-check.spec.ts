import type { BrowserContext, Page } from '@playwright/test';
import {
  expect,
  loginAsUser,
  loginEventAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  STEAM_FRIEND_ID_CHECK_EVENT_NAME,
  STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID,
  STEAM_FRIEND_ID_CHECK_FLAGGED_PK,
  STEAM_FRIEND_ID_CHECK_LEGACY_PK,
  STEAM_FRIEND_ID_CHECK_NO_ID_PK,
  STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID,
  STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
  STEAM_FRIEND_ID_CHECK_UNCHECKED_PK,
  STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID,
  STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID,
  STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK,
} from '../../fixtures/constants';

type StubResult = 'exists' | 'missing' | 'unreachable';

interface SignupRow {
  id: number;
  user: number;
}

async function resetUser(context: BrowserContext, userPk: number) {
  const resp = await context.request.post(
    `${API_URL}/tests/steam-friend-id-check/reset/`,
    { data: { user_pk: userPk } },
  );
  expect(resp.status(), await resp.text()).toBe(200);
}

async function stubLookup(
  context: BrowserContext,
  accountId: number,
  result: StubResult,
  userPk: number,
) {
  const resp = await context.request.post(
    `${API_URL}/tests/steam-lookup-stub/`,
    {
      data: { account_id: accountId, result, reset_budget_user_id: userPk },
    },
  );
  expect(resp.status(), await resp.text()).toBe(200);
}

async function findEventId(context: BrowserContext): Promise<number> {
  const resp = await context.request.get(
    `${API_URL}/events/?search=${encodeURIComponent(STEAM_FRIEND_ID_CHECK_EVENT_NAME)}`,
  );
  expect(resp.ok()).toBeTruthy();
  const data = (await resp.json()) as
    | Array<{ id: number; name: string }>
    | { results: Array<{ id: number; name: string }> };
  const events = Array.isArray(data) ? data : data.results;
  const event = events.find((e) => e.name === STEAM_FRIEND_ID_CHECK_EVENT_NAME);
  expect(
    event,
    `${STEAM_FRIEND_ID_CHECK_EVENT_NAME} not populated`,
  ).toBeTruthy();
  return (event as { id: number }).id;
}

async function signupFor(
  context: BrowserContext,
  eventId: number,
  userPk: number,
): Promise<SignupRow> {
  const resp = await context.request.get(
    `${API_URL}/events/signups/?event=${eventId}`,
  );
  expect(resp.ok()).toBeTruthy();
  const rows: SignupRow[] = await resp.json();
  const row = rows.find((r) => r.user === userPk);
  expect(row, `no signup for user ${userPk}`).toBeTruthy();
  return row as SignupRow;
}

async function visitSignedIn(page: Page, path: string) {
  const currentUser = page.waitForResponse(
    (r) => r.url().includes('/api/current_user') && r.ok(),
  );
  await visitAndWaitForHydration(page, path);
  await currentUser;
}

test.describe('Events - Steam Friend ID check at signup (@cicd)', () => {
  test('a stored Friend ID Steam cannot find is corrected in the signup modal', async ({
    context,
    page,
  }) => {
    await resetUser(context, STEAM_FRIEND_ID_CHECK_UNCHECKED_PK);
    await stubLookup(
      context,
      STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID,
      'missing',
      STEAM_FRIEND_ID_CHECK_UNCHECKED_PK,
    );
    await stubLookup(
      context,
      STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID,
      'exists',
      STEAM_FRIEND_ID_CHECK_UNCHECKED_PK,
    );
    const eventId = await findEventId(context);
    await loginAsUser(context, STEAM_FRIEND_ID_CHECK_UNCHECKED_PK);

    await visitSignedIn(page, `/events/${eventId}`);
    await expect(page.getByTestId('friend-id-banner')).toHaveCount(0);
    await page.getByTestId('event-signup-btn').click();

    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible({ timeout: 10000 });
    const field = modal.getByTestId('signup-friend-id');
    await expect(field).toBeVisible();
    await expect(
      modal.getByText(
        `Steam couldn't find ${STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID}.`,
        { exact: false },
      ),
    ).toBeVisible();
    await expect(modal.getByTestId('event-signup-error')).toHaveCount(0);
    await expect(page.getByTestId('friend-id-banner')).toContainText(
      `Steam couldn't find Friend ID ${STEAM_FRIEND_ID_CHECK_UNCHECKED_FRIEND_ID}`,
    );

    await field.fill(
      String(STEAM_FRIEND_ID_CHECK_UNCHECKED_REPLACEMENT_FRIEND_ID),
    );
    await modal.getByTestId('event-signup-submit-btn').click();

    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible({
      timeout: 10000,
    });
    await expect(modal).toHaveCount(0);
    await expect(page.getByTestId('friend-id-banner')).toHaveCount(0);
  });

  test('a member without a Friend ID sees a dismissible banner and adds one', async ({
    browser,
    context,
    page,
  }) => {
    await resetUser(context, STEAM_FRIEND_ID_CHECK_NO_ID_PK);
    await stubLookup(
      context,
      STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID,
      'exists',
      STEAM_FRIEND_ID_CHECK_NO_ID_PK,
    );
    await loginAsUser(context, STEAM_FRIEND_ID_CHECK_NO_ID_PK);

    await visitSignedIn(page, '/');
    const banner = page.getByTestId('friend-id-banner');
    await expect(banner).toContainText(
      'Add your Steam Friend ID so organizers can invite you to lobbies.',
    );
    await page.getByTestId('friend-id-banner-dismiss').click();
    await expect(banner).toHaveCount(0);

    const reloaded = page.waitForResponse(
      (r) => r.url().includes('/api/current_user') && r.ok(),
    );
    await page.reload();
    await reloaded;
    await expect(page.getByTestId('user-avatar').first()).toBeVisible();
    expect(
      await page.evaluate(
        (key) => window.sessionStorage.getItem(key),
        `df:friend-id-banner-dismissed:${STEAM_FRIEND_ID_CHECK_NO_ID_PK}:missing`,
      ),
    ).toBe('1');
    await expect(banner).toHaveCount(0);

    const fresh = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      await loginAsUser(fresh, STEAM_FRIEND_ID_CHECK_NO_ID_PK);
      const freshPage = await fresh.newPage();
      await visitSignedIn(freshPage, '/');
      const freshBanner = freshPage.getByTestId('friend-id-banner');
      await expect(freshBanner).toBeVisible();

      const update = freshPage.getByTestId('friend-id-banner-update');
      await expect(update).toHaveAttribute(
        'href',
        `/user/${STEAM_FRIEND_ID_CHECK_NO_ID_PK}?edit=true`,
      );
      await update.click();
      // The profile page strips ?edit=true as soon as it opens the editor.
      const input = freshPage.getByTestId('edit-user-friend-id');
      await expect(input).toBeVisible({ timeout: 10000 });
      await expect(freshPage).toHaveURL(
        new RegExp(`/user/${STEAM_FRIEND_ID_CHECK_NO_ID_PK}$`),
      );
      await input.fill(
        String(STEAM_FRIEND_ID_CHECK_NO_ID_REPLACEMENT_FRIEND_ID),
      );
      await freshPage.getByTestId('edit-user-save').click();

      await expect(input).toHaveCount(0, { timeout: 10000 });
      await expect(freshBanner).toHaveCount(0);
    } finally {
      await fresh.close();
    }
  });

  test('a flagged member checks the same Friend ID again from the profile editor', async ({
    context,
    page,
  }) => {
    await resetUser(context, STEAM_FRIEND_ID_CHECK_FLAGGED_PK);
    await stubLookup(
      context,
      STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID,
      'exists',
      STEAM_FRIEND_ID_CHECK_FLAGGED_PK,
    );
    await loginAsUser(context, STEAM_FRIEND_ID_CHECK_FLAGGED_PK);

    await visitSignedIn(page, '/');
    const banner = page.getByTestId('friend-id-banner');
    await expect(banner).toContainText(
      `Steam couldn't find Friend ID ${STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID}. Please check and update it.`,
    );
    await page.getByTestId('friend-id-banner-update').click();

    await expect(
      page.getByTestId('edit-user-friend-id-not-found-hint'),
    ).toBeVisible({ timeout: 10000 });
    await expect(page.getByTestId('edit-user-friend-id')).toHaveValue(
      String(STEAM_FRIEND_ID_CHECK_FLAGGED_FRIEND_ID),
    );
    await page.getByTestId('edit-user-friend-id-recheck').click();

    await expect(page.getByTestId('edit-user-friend-id')).toHaveCount(0, {
      timeout: 10000,
    });
    await expect(banner).toHaveCount(0);
  });

  test('Steam being unreachable admits the member and marks the signup unconfirmed', async ({
    browser,
    context,
    page,
  }) => {
    await resetUser(context, STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK);
    await resetUser(context, STEAM_FRIEND_ID_CHECK_LEGACY_PK);
    await stubLookup(
      context,
      STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID,
      'unreachable',
      STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK,
    );
    const eventId = await findEventId(context);
    await loginAsUser(context, STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK);

    await visitSignedIn(page, `/events/${eventId}`);
    await page.getByTestId('event-signup-btn').click();
    await expect(
      page.getByText(
        `Steam couldn't be reached to confirm your Friend ID ${STEAM_FRIEND_ID_CHECK_UNREACHABLE_FRIEND_ID}. You're signed up; organizers will see it as unconfirmed.`,
      ),
    ).toBeVisible({ timeout: 10000 });
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible();
    await expect(page.getByTestId('event-signup-modal')).toHaveCount(0);
    await expect(page.getByTestId('friend-id-banner')).toHaveCount(0);

    const staff = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      await loginEventAdmin(staff);
      const unreachable = await signupFor(
        staff,
        eventId,
        STEAM_FRIEND_ID_CHECK_UNREACHABLE_PK,
      );
      const legacy = await signupFor(
        staff,
        eventId,
        STEAM_FRIEND_ID_CHECK_LEGACY_PK,
      );

      const staffPage = await staff.newPage();
      await visitAndWaitForHydration(staffPage, `/events/${eventId}`);
      await staffPage.getByTestId('event-tab-signups').click();
      await expect(
        staffPage.getByTestId(`signup-friend-id-unconfirmed-${unreachable.id}`),
      ).toBeVisible({ timeout: 10000 });
      await expect(
        staffPage.getByTestId(`event-signup-row-${legacy.id}`),
      ).toBeVisible();
      await expect(
        staffPage.getByTestId(`signup-friend-id-unconfirmed-${legacy.id}`),
      ).toHaveCount(0);
      await expect(
        staffPage.getByTestId(`signup-friend-id-not-found-${legacy.id}`),
      ).toHaveCount(0);
    } finally {
      await staff.close();
    }
  });
});
