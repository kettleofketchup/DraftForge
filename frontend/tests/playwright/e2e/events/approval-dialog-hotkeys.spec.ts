import type { BrowserContext, Locator, Page } from '@playwright/test';
import {
  boardRowAction,
  expect,
  getEventsTestData,
  loginEventAdmin,
  loginEventPlayer,
  openBoardRowMenu,
  openRosterTab,
  postWithCsrf,
  test,
  visitAndWaitForHydration,
  type EventInfo,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { CreatedEvents } from '../../fixtures/events';

interface Signup {
  id: number;
  status: string;
}

let eventInfo: EventInfo;
const created = new CreatedEvents();

// Not E2E_TEMP_EVENT_PREFIX: resetEventsData in other specs deletes those.
async function createPendingSignup(context: BrowserContext, label: string) {
  await loginEventAdmin(context);
  const name = `Approval Hotkeys ${label} ${Date.now()}`;
  const eventResp = await postWithCsrf(context, `${API_URL}/events/`, {
    organization: eventInfo.orgPk,
    name,
    scheduled_at: new Date(Date.now() + 86400000).toISOString(),
    tournament_name: name,
    tournament_league: eventInfo.eventsLeaguePk,
    tournament_type: 'single_elimination',
    game_type: 1,
    // Rejecting a pending row needs no reason under this policy.
    staff_reason_policy: 'placements',
    auto_approve: false,
  });
  expect(eventResp.ok(), await eventResp.text()).toBeTruthy();
  const event = await eventResp.json();
  created.add(event.id);
  const open = await postWithCsrf(
    context,
    `${API_URL}/events/${event.id}/open_signups/`,
    {},
  );
  expect(open.ok(), await open.text()).toBeTruthy();

  await loginEventPlayer(context);
  const signupResp = await postWithCsrf(
    context,
    `${API_URL}/events/${event.id}/signup/`,
    { intent: 'rsvp' },
  );
  expect(signupResp.ok(), await signupResp.text()).toBeTruthy();
  const signup: Signup = await signupResp.json();
  expect(['rsvp', 'pending_approval']).toContain(signup.status);

  await loginEventAdmin(context);
  return { eventId: event.id as number, signup };
}

async function signupStatus(
  context: BrowserContext,
  eventId: number,
  signupId: number,
) {
  const response = await context.request.get(
    `${API_URL}/events/signups/?event=${eventId}`,
  );
  expect(response.ok()).toBeTruthy();
  const signups: Signup[] = await response.json();
  return signups.find((s) => s.id === signupId)?.status;
}

async function openApprovalDialog(
  page: Page,
  eventId: number,
  signupId: number,
) {
  await visitAndWaitForHydration(page, `/events/${eventId}`);
  await openRosterTab(page);
  await expect(page.getByTestId(`event-signup-row-${signupId}`)).toBeVisible({
    timeout: 10000,
  });
  await boardRowAction(page, signupId, `approve-signup-${signupId}`);
  const dialog = page.locator('[role="dialog"]');
  await expect(dialog).toBeVisible({ timeout: 5000 });
  return dialog;
}

/** The MMR input is focused, on screen and clear of the sticky footer. */
async function expectInputReady(dialog: Locator) {
  const input = dialog.getByTestId('mmr-input');
  await expect(input).toBeFocused();
  await expect(input).toBeInViewport({ ratio: 1 });
  const footer = dialog.getByTestId('mmr-modal-approve').locator('..');
  await expect
    .poll(async () => {
      const [i, f] = await Promise.all([
        input.boundingBox(),
        footer.boundingBox(),
      ]);
      return i != null && f != null && i.y + i.height <= f.y;
    })
    .toBe(true);
  return input;
}

test.describe('Events - approval dialog keyboard shortcuts (@cicd)', () => {
  test.setTimeout(60_000);

  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      eventInfo = await getEventsTestData(context);
    } finally {
      await context.close();
    }
  });

  test.afterEach(async ({ browser }) => {
    await created.flush(browser);
  });

  test('Enter opens the confirm step and Enter approves with the suggested MMR', async ({
    context,
    page,
  }) => {
    const { eventId, signup } = await createPendingSignup(context, 'approve');
    const dialog = await openApprovalDialog(page, eventId, signup.id);

    for (const [testId, hotkey] of [
      ['mmr-modal-close', '⎋'],
      ['mmr-modal-reject', '⇧R'],
      ['mmr-modal-approve', '↵'],
    ]) {
      await expect(dialog.getByTestId(testId)).toHaveAttribute(
        'data-hotkey',
        hotkey,
      );
    }

    const input = await expectInputReady(dialog);
    const suggested = await input.inputValue();
    expect(suggested).toMatch(/^\d+$/);

    await page.keyboard.press('Enter');
    const confirm = page.getByTestId('mmr-confirm-approve');
    await expect(confirm).toBeVisible({ timeout: 5000 });

    const approveResp = page.waitForResponse(
      (r) =>
        r.url().includes(`/events/signups/${signup.id}/approve/`) &&
        r.request().method() === 'POST',
    );
    await page.keyboard.press('Enter');
    const response = await approveResp;
    expect(response.ok(), await response.text()).toBeTruthy();
    expect(response.request().postDataJSON().mmr).toBe(Number(suggested));
    expect((await response.json()).status).toBe('approved');

    await expect(confirm).not.toBeVisible({ timeout: 10000 });
    await expect(dialog).not.toBeVisible({ timeout: 10000 });
    await expect
      .poll(() => signupStatus(context, eventId, signup.id))
      .toBe('approved');
    const menu = await openBoardRowMenu(page, signup.id);
    await expect(menu.getByTestId(`signup-confirm-${signup.id}`)).toBeVisible();
    await expect(menu.getByTestId(`approve-signup-${signup.id}`)).toHaveCount(
      0,
    );
  });

  test('plain r does nothing and Shift+R rejects', async ({
    context,
    page,
  }) => {
    const { eventId, signup } = await createPendingSignup(context, 'reject');
    const dialog = await openApprovalDialog(page, eventId, signup.id);
    const input = await expectInputReady(dialog);
    const suggested = await input.inputValue();

    let rejectCalls = 0;
    page.on('request', (r) => {
      if (r.url().includes(`/events/signups/${signup.id}/reject/`)) {
        rejectCalls += 1;
      }
    });

    await page.keyboard.press('r');
    // Away from the input too: a plain r on the dialog body stays inert.
    await dialog.getByTestId('mmr-modal-game-title').click();
    await page.keyboard.press('r');
    await expect(dialog).toBeVisible();
    await expect(input).toHaveValue(suggested);
    await expect(page.getByTestId('mmr-confirm-approve')).toHaveCount(0);
    expect(rejectCalls).toBe(0);
    expect(['rsvp', 'pending_approval']).toContain(
      await signupStatus(context, eventId, signup.id),
    );

    const rejectResp = page.waitForResponse(
      (r) =>
        r.url().includes(`/events/signups/${signup.id}/reject/`) &&
        r.request().method() === 'POST',
    );
    await page.keyboard.press('Shift+R');
    expect((await rejectResp).ok()).toBeTruthy();
    await expect(page.getByTestId('staff-reason-dialog')).toHaveCount(0);
    await expect(dialog).not.toBeVisible({ timeout: 10000 });
    await expect
      .poll(() => signupStatus(context, eventId, signup.id))
      .toBe('rejected');
  });

  test('the MMR input opens in view under the rank proof at phone width', async ({
    context,
    page,
  }) => {
    const { eventId, signup } = await createPendingSignup(context, 'phone');
    const start = await postWithCsrf(
      context,
      `${API_URL}/events/${eventId}/start_roll_call/`,
      {},
    );
    expect(start.ok(), await start.text()).toBeTruthy();

    await page.setViewportSize({ width: 390, height: 844 });
    await visitAndWaitForHydration(page, `/rollcall/${eventId}`);
    const approve = page
      .getByTestId(`rollcall-row-${signup.id}`)
      .getByTestId('rollcall-approve-btn');
    await expect(approve).toBeVisible({ timeout: 10000 });
    await approve.click();

    const dialog = page.locator('[role="dialog"]');
    await expect(dialog).toBeVisible({ timeout: 5000 });
    // event_player_1's seeded profile carries a rank screenshot.
    await expect(dialog.locator('img').first()).toBeVisible();
    await expectInputReady(dialog);
    await dialog.getByTestId('mmr-modal-close').click();
    await expect(dialog).not.toBeVisible();
  });
});
