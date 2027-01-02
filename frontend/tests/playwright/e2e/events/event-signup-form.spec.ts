/**
 * Event Signup Form E2E Tests
 *
 * Covers the new EventSignupModal:
 *   - Skip-the-form fast path (complete profile bypasses modal)
 *   - Modal opens for incomplete profile with all expected sections
 *   - rank_status="never" reveals Battle Cup Tier (not Medal/Star)
 *   - Screenshot-required event surfaces URL field
 *   - Maybe path uses same modal with different submit label
 *   - Linked Steam account satisfies Friend ID (Deadlock event fast path)
 *   - Upgrade tentative -> rsvp re-runs gap evaluation, keeping the signup row
 *   - Re-sign-up after cancelling keeps the signup row (#493)
 *   - Mobile viewport renders Sheet variant with sticky submit
 *
 * Notes
 *   - Fast-path / upgrade tests use `E2E Signup Event` because event_player_1's
 *     populate profile (active rank, Legend 3, positions, no Friend ID required)
 *     satisfies that event's requirements.
 *   - A linked Steam account meets the friend-ID gate (#574), so the Deadlock
 *     event (friend ID is its only gate) takes the fast path for
 *     event_player_no_profile.
 *   - Modal-presence tests use the screenshot event, whose Dota rank and
 *     position gates the no-profile player cannot meet, so the modal opens.
 */

import { expect, type BrowserContext, type Page } from '@playwright/test';
import {
  getEventsTestData,
  loginEventPlayer,
  loginEventPlayerNoProfile,
  openRosterTab,
  resetEventsData,
  type EventInfo,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { getEventsSeedData } from '../../fixtures/events';
import { test } from '../../fixtures/external-apis';

async function getEventByName(
  context: BrowserContext,
  name: string,
): Promise<number> {
  const resp = await context.request.get(
    `${API_URL}/events/?search=${encodeURIComponent(name)}`,
  );
  if (!resp.ok()) throw new Error(`Event lookup failed: ${resp.status()}`);
  const data = (await resp.json()) as
    | Array<{ id?: number; pk?: number; name: string }>
    | { results: Array<{ id?: number; pk?: number; name: string }> };
  const events = Array.isArray(data) ? data : data.results;
  const found = events.find((e) => e.name === name);
  if (!found)
    throw new Error(`Event not found: ${name}. Run just db::populate::all`);
  const id = found.pk ?? found.id;
  if (id == null) throw new Error(`Event '${name}' has no pk/id field`);
  return id;
}

// event_player_no_profile has no game profile but a linked Steam account
// (steam_id_64 76561198900199999 in backend/tests/data/users.py).
const NO_PROFILE_STEAM_ACCOUNT_ID = 939934271;

async function cancelRsvp(page: Page): Promise<void> {
  await page.getByTestId('event-cancel-rsvp-btn').click();
  await page
    .getByRole('alertdialog')
    .getByRole('button', { name: 'Cancel RSVP' })
    .click();
  await expect(page.getByTestId('event-signup-btn')).toBeVisible({
    timeout: 10000,
  });
}

let playerUserId: number | undefined;

async function playerSignupId(
  context: BrowserContext,
  eventId: number,
): Promise<number> {
  playerUserId ??= (await getEventsSeedData(context)).users.player;
  const resp = await context.request.get(
    `${API_URL}/events/signups/?event=${eventId}`,
  );
  expect(resp.ok()).toBeTruthy();
  const signups: { id: number; user: number }[] = await resp.json();
  const mine = signups.filter((s) => s.user === playerUserId);
  expect(mine).toHaveLength(1);
  return mine[0].id;
}

async function expectInLineSince(page: Page, signupId: number): Promise<void> {
  await openRosterTab(page);
  await expect(
    page.getByTestId(`board-signed-up-at-${signupId}`).locator('time'),
  ).toBeVisible({ timeout: 10000 });
}

let eventInfo: EventInfo;

test.describe('Event Signup Form (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    eventInfo = await getEventsTestData(context);
    await context.close();
  });

  test.beforeEach(async ({ context }) => {
    // Reset signups between tests so state from a previous run (rsvp/tentative)
    // doesn't change which buttons are visible on the event page.
    await resetEventsData(context);
  });

  test('complete profile uses fast path (no modal)', async ({
    page,
    context,
  }) => {
    await loginEventPlayer(context);
    // event_player_1 has rank_status=active, rank_medal=Legend 3, positions set,
    // and rank_screenshot — complete for E2E Signup Event (Dota 2, no extras).
    await page.goto(`/events/${eventInfo.pk}`);
    await page.getByTestId('event-signup-btn').click();
    // Fast path: no modal opens, the signup is created, and the cancel button
    // appears in its place.
    await expect(page.getByTestId('event-signup-modal')).toHaveCount(0);
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible({
      timeout: 10000,
    });
  });

  test('incomplete profile opens modal with all sections', async ({
    page,
    context,
  }) => {
    await loginEventPlayerNoProfile(context);
    const eventId = await getEventByName(
      context,
      'Test Dota Event With Screenshot',
    );
    await page.goto(`/events/${eventId}`);
    await page.getByTestId('event-signup-btn').click();
    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    // A linked Steam account satisfies the friend-ID gate (#574): the section
    // shows the account ID as a prefilled summary instead of an empty field.
    await expect(
      modal.getByTestId('signup-prefilled-summary-friend-id'),
    ).toContainText(String(NO_PROFILE_STEAM_ACCOUNT_ID));
    await expect(modal.getByTestId('signup-rank-status')).toBeVisible();
    await expect(modal.getByTestId('position-choices')).toBeVisible();
  });

  test('rank_status="never" reveals Battle Cup Tier (not Medal/Star)', async ({
    page,
    context,
  }) => {
    await loginEventPlayerNoProfile(context);
    const eventId = await getEventByName(
      context,
      'Test Dota Event With Screenshot',
    );
    await page.goto(`/events/${eventId}`);
    await page.getByTestId('event-signup-btn').click();
    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    await modal.getByTestId('signup-rank-status-never').click();
    await expect(modal.getByTestId('signup-battlecup-tier')).toBeVisible();
    await expect(modal.getByTestId('signup-rank-medal')).toHaveCount(0);
    await expect(modal.getByTestId('signup-rank-star')).toHaveCount(0);
  });

  test('screenshot-required event surfaces URL field', async ({
    page,
    context,
  }) => {
    await loginEventPlayerNoProfile(context);
    const eventId = await getEventByName(
      context,
      'Test Dota Event With Screenshot',
    );
    await page.goto(`/events/${eventId}`);
    await page.getByTestId('event-signup-btn').click();
    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    await modal.getByTestId('signup-rank-status-active').click();
    await modal.getByTestId('signup-rank-medal').click();
    await page.getByRole('option', { name: 'Legend', exact: true }).click();
    await modal.getByTestId('signup-rank-star').click();
    await page.getByRole('option', { name: 'Star 1', exact: true }).click();
    await expect(modal.getByTestId('signup-screenshot-url')).toBeVisible();
  });

  test('long modal body scrolls with the mouse wheel above the footer (#799)', async ({
    page,
    context,
  }) => {
    await page.setViewportSize({ width: 1280, height: 600 });
    await loginEventPlayerNoProfile(context);
    const eventId = await getEventByName(
      context,
      'Test Dota Event With Screenshot',
    );
    await page.goto(`/events/${eventId}`);
    await page.getByTestId('event-signup-btn').click();
    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    await modal.getByTestId('signup-rank-status-active').click();

    const viewport = modal.locator(
      '[data-testid="event-signup-modal-body"] [data-slot="scroll-area-viewport"]',
    );
    const footerTop = await modal
      .getByTestId('event-signup-submit-btn')
      .evaluate((btn) => btn.parentElement!.getBoundingClientRect().top);
    const metrics = await viewport.evaluate((el) => ({
      clientHeight: el.clientHeight,
      scrollHeight: el.scrollHeight,
      bottom: el.getBoundingClientRect().bottom,
    }));
    expect(metrics.scrollHeight).toBeGreaterThan(metrics.clientHeight);
    expect(metrics.bottom).toBeLessThanOrEqual(footerTop + 1);

    await viewport.hover();
    await page.mouse.wheel(0, 2000);
    await expect
      .poll(() => viewport.evaluate((el) => el.scrollTop))
      .toBeGreaterThan(0);
    await expect(modal.getByTestId('signup-rank-medal')).toBeInViewport();
  });

  test('tentative path uses same modal with different submit label', async ({
    page,
    context,
  }) => {
    await loginEventPlayerNoProfile(context);
    const eventId = await getEventByName(
      context,
      'Test Dota Event With Screenshot',
    );
    await page.goto(`/events/${eventId}`);
    await page.getByTestId('event-tentative-btn').click();
    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    await expect(modal.getByTestId('event-signup-submit-btn')).toContainText(
      'Sign up as Maybe',
    );
  });

  test('linked Steam account satisfies Friend ID on a Deadlock event', async ({
    page,
    context,
  }) => {
    // Friend ID is the Deadlock event's only gate, and the linked Steam
    // account meets it (#574), so the signup takes the fast path.
    await loginEventPlayerNoProfile(context);
    const eventId = await getEventByName(context, 'Test Deadlock Event');
    await page.goto(`/events/${eventId}`);
    const signupBtn = page.getByTestId('event-signup-btn');
    const cancelBtn = page.getByTestId('event-cancel-rsvp-btn');
    // resetEventsData only clears the E2E Signup Event, so cancel an RSVP
    // left on this event by an earlier run.
    await expect(signupBtn.or(cancelBtn)).toBeVisible({ timeout: 10000 });
    if (await cancelBtn.isVisible()) await cancelRsvp(page);
    await signupBtn.click();
    await expect(page.getByTestId('event-signup-modal')).toHaveCount(0);
    await expect(cancelBtn).toBeVisible({ timeout: 10000 });
    await cancelRsvp(page);
  });

  test('upgrade tentative to rsvp re-runs gap evaluation', async ({
    page,
    context,
  }) => {
    // event_player_1's profile is complete for E2E Signup Event, so both the
    // tentative button AND the upgrade-to-rsvp button take the fast path.
    await loginEventPlayer(context);
    await page.goto(`/events/${eventInfo.pk}`);
    await page.getByTestId('event-tentative-btn').click();
    await expect(page.getByTestId('event-cancel-tentative-btn')).toBeVisible({
      timeout: 10000,
    });
    await expect(page.getByTestId('event-upgrade-rsvp-btn')).toBeVisible();
    const tentativeId = await playerSignupId(context, eventInfo.pk);
    await page.getByTestId('event-upgrade-rsvp-btn').click();
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible({
      timeout: 10000,
    });
    await expect(page.getByTestId('event-cancel-tentative-btn')).toHaveCount(0);
    expect(await playerSignupId(context, eventInfo.pk)).toBe(tentativeId);
    await expectInLineSince(page, tentativeId);
  });

  test('cancelled signup can sign up again', async ({ page, context }) => {
    await loginEventPlayer(context);
    await page.goto(`/events/${eventInfo.pk}`);
    await page.getByTestId('event-signup-btn').click();
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible({
      timeout: 10000,
    });
    const firstId = await playerSignupId(context, eventInfo.pk);
    await cancelRsvp(page);
    await page.getByTestId('event-signup-btn').click();
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible({
      timeout: 10000,
    });
    expect(await playerSignupId(context, eventInfo.pk)).toBe(firstId);
    await expectInLineSince(page, firstId);
  });

  test('mobile viewport renders Sheet variant with sticky submit', async ({
    page,
    context,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await loginEventPlayerNoProfile(context);
    const eventId = await getEventByName(
      context,
      'Test Dota Event With Screenshot',
    );
    await page.goto(`/events/${eventId}`);
    // The signup button is testid-tagged regardless of nav state.
    const signupBtn = page.getByTestId('event-signup-btn');
    await signupBtn.scrollIntoViewIfNeeded();
    await signupBtn.click();
    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    // Sticky submit footer must remain in viewport without scrolling.
    await expect(modal.getByTestId('event-signup-submit-btn')).toBeInViewport();
  });
});
