import type { BrowserContext } from '@playwright/test';
import {
  boardRowAction,
  expect,
  loginEventAdmin,
  openBoardRowMenu,
  openRosterTab,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';

interface Target {
  user_pk: number;
  signup_id: number;
}

interface Setup {
  event_id: number;
  staff_target: Target;
  self_target: Target;
}

async function setup(context: BrowserContext): Promise<Setup> {
  const response = await context.request.post(
    `${API_URL}/tests/events/signup-friend-id/setup/`,
  );
  expect(response.ok(), await response.text()).toBeTruthy();
  const data: Setup & { statuses: string[] } = await response.json();
  expect(data.statuses).toEqual(['pending_approval', 'pending_approval']);
  return data;
}

function freshFriendId(): string {
  return String(700_000_000 + Math.floor(Math.random() * 100_000_000));
}

async function signupUnmet(
  context: BrowserContext,
  eventId: number,
  signupId: number,
): Promise<string[] | undefined> {
  const response = await context.request.get(
    `${API_URL}/events/signups/?event=${eventId}`,
  );
  expect(response.ok()).toBeTruthy();
  const rows: { id: number; unmet_requirements?: string[] }[] =
    await response.json();
  return rows.find((r) => r.id === signupId)?.unmet_requirements;
}

test.describe('Events - fill a missing Friend ID on a held signup (@cicd)', () => {
  test.describe.configure({ mode: 'serial' });

  test('staff set the Friend ID from the approval list', async ({
    context,
    page,
  }) => {
    const data = await setup(context);
    const signupId = data.staff_target.signup_id;
    await loginEventAdmin(context);

    await visitAndWaitForHydration(page, `/events/${data.event_id}`);
    await openRosterTab(page);
    const reason = page.getByTestId(`signup-hold-reason-${signupId}`);
    await expect(reason).toContainText('Steam friend ID missing', {
      timeout: 10_000,
    });

    await boardRowAction(page, signupId, `signup-set-friend-id-${signupId}`);
    const dialog = page.getByTestId('staff-friend-id-dialog');
    await expect(dialog).toBeVisible();
    await dialog
      .getByTestId('staff-friend-id-dialog-input')
      .fill(freshFriendId());
    await dialog.getByTestId('staff-friend-id-dialog-save').click();

    await expect(dialog).toBeHidden({ timeout: 10_000 });
    await expect(reason).toContainText('No unmet rules', { timeout: 10_000 });
    const menu = await openBoardRowMenu(page, signupId);
    await expect(menu.getByTestId(`signup-remove-${signupId}`)).toBeVisible();
    await expect(
      menu.getByTestId(`signup-set-friend-id-${signupId}`),
    ).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(
      page.getByTestId(`event-signup-status-${signupId}`),
    ).toContainText('Pending');

    expect(await signupUnmet(context, data.event_id, signupId)).not.toContain(
      'steam_id_missing',
    );
  });

  test('a held member adds their own Steam ID', async ({ context, page }) => {
    const data = await setup(context);
    await loginAsUser(context, data.self_target.user_pk);

    await visitAndWaitForHydration(page, `/events/${data.event_id}`);
    const pending = page.getByTestId('event-my-signup-pending');
    await expect(pending).toContainText('Steam friend ID missing', {
      timeout: 10_000,
    });

    await page.getByTestId('event-add-friend-id-btn').click();
    const dialog = page.getByTestId('my-friend-id-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByTestId('my-friend-id-dialog-input').fill(freshFriendId());
    await dialog.getByTestId('my-friend-id-dialog-save').click();

    await expect(dialog).toBeHidden({ timeout: 10_000 });
    await expect(page.getByTestId('event-add-friend-id-btn')).toHaveCount(0, {
      timeout: 10_000,
    });
    await expect(pending).toHaveText('Pending approval');

    expect(
      await signupUnmet(context, data.event_id, data.self_target.signup_id),
    ).not.toContain('steam_id_missing');
  });
});
