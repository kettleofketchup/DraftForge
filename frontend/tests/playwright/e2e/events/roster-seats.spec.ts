/**
 * Staff-granted seats (#522): the Signups tab's seat board holds, grants and
 * releases reserved, captain and held seats; the Discord signup post marks the
 * seat holder and lists the open and held seats.
 *
 * Builds a temp event in the Events Test Org with one captain seat on a
 * three-seat roster, so two members are seated and the third waits.
 */

import type { BrowserContext, Locator, Page } from '@playwright/test';
import {
  expect,
  getEventsTestData,
  loginEventAdmin,
  resetEventsData,
  test,
  visitAndWaitForHydration,
  type EventInfo,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  CreatedEvents,
  patchWithCsrf,
  postWithCsrf,
  tempEventName,
} from '../../fixtures/events';

interface SignupRow {
  id: number;
  user: number;
  status: string;
}

interface SeatRow {
  id: number;
  kind: string;
  signup: number | null;
}

interface PreviewField {
  name: string;
  value: string;
}

const PLAYERS = [5005, 5006, 5007];
const TEMPLATE = {
  rosters: [
    {
      key: 'main',
      name: 'Main',
      capacity: 4,
      special_seats: [{ kind: 'captain', count: 1 }],
    },
  ],
};

const BOARD_TEMPLATE = {
  rosters: [
    {
      key: 'main',
      name: 'Main',
      capacity: 10,
      special_seats: [
        { kind: 'captain', count: 2 },
        { kind: 'reserved', count: 1, label: 'Sponsor' },
      ],
    },
  ],
};

let eventInfo: EventInfo;
const created = new CreatedEvents();

async function signedUpFields(
  page: Page,
  eventId: number,
): Promise<PreviewField[]> {
  const resp = await postWithCsrf(
    page.context(),
    `${API_URL}/events/discord-preview/`,
    {
      kind: 'signup_post',
      context: { type: 'event', event_id: eventId },
      values: {},
    },
  );
  expect(resp.ok(), await resp.text()).toBeTruthy();
  const body = await resp.json();
  return body.messages[0].embeds[1].fields as PreviewField[];
}

async function createSeatEvent(
  context: BrowserContext,
  template: { rosters: { capacity: number }[] },
): Promise<number> {
  const createResp = await postWithCsrf(
    context,
    `${API_URL}/events/?open_signups=true`,
    {
      organization: eventInfo.orgPk,
      name: tempEventName('Roster Seats'),
      description: 'Staff seats',
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      tournament_name: 'Roster Seats Tournament',
      tournament_league: eventInfo.leaguePk,
      tournament_type: 'single_elimination',
      game_type: 1,
      draft_type: 'shuffle',
      people_per_team: 5,
      number_of_teams: 2,
      max_players: template.rosters[0].capacity,
      auto_approve: true,
      timezone: 'America/New_York',
    },
  );
  expect(createResp.ok()).toBeTruthy();
  const eventId = (await createResp.json()).id as number;
  created.add(eventId);
  const patchResp = await patchWithCsrf(
    context,
    `${API_URL}/events/${eventId}/`,
    { roster_template: template },
  );
  expect(patchResp.ok(), await patchResp.text()).toBeTruthy();

  return eventId;
}

async function heights(locator: Locator): Promise<number[]> {
  const boxes = await locator.evaluateAll((els) =>
    els.map((el) => Math.round(el.getBoundingClientRect().height)),
  );
  return boxes;
}

test.describe('Staff-granted seats (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    eventInfo = await getEventsTestData(context);
    await context.close();
  });

  test.beforeEach(async ({ context }) => {
    await resetEventsData(context);
    await loginEventAdmin(context);
  });

  test.afterEach(async ({ browser }) => {
    await created.flush(browser);
  });

  test('hold, grant and release seats from the seat board', async ({
    context,
    page,
  }) => {
    const eventId = await createSeatEvent(context, TEMPLATE);

    await visitAndWaitForHydration(page, `/events/${eventId}`);
    await page.getByTestId('event-tab-signups').click();
    const board = page.getByTestId('roster-seats-panel');
    await expect(board).toBeVisible();

    // A hold takes the last general seat before anyone signs up.
    await board.getByTestId('roster-seat-hold-main').click();
    const hold = page.getByTestId('hold-seat-dialog');
    await hold.getByTestId('hold-seat-note').fill('Returning coach');
    await hold.getByTestId('hold-seat-confirm').click();
    await expect(hold).toHaveCount(0);
    await expect(board.getByText('for Returning coach')).toBeVisible();

    const bulkResp = await context.request.post(
      `${API_URL}/tests/events/${eventId}/bulk-rsvp/`,
      { data: { user_pks: PLAYERS } },
    );
    expect(bulkResp.ok()).toBeTruthy();
    const rows: SignupRow[] = await (
      await context.request.get(`${API_URL}/events/signups/?event=${eventId}`)
    ).json();
    const byUser = new Map(rows.map((r) => [r.user, r]));
    expect(PLAYERS.map((pk) => byUser.get(pk)?.status)).toEqual([
      'approved',
      'approved',
      'waitlisted',
    ]);
    const waiting = byUser.get(5007)!;

    const seats: SeatRow[] = (
      await (
        await context.request.get(`${API_URL}/events/${eventId}/rosters/`)
      ).json()
    ).rosters[0].seats;
    const captain = seats.find((s) => s.kind === 'captain')!;

    await page.reload();
    await page.getByTestId('event-tab-signups').click();
    await expect(
      board.getByTestId(`roster-seat-chip-${captain.id}`),
    ).toHaveText(/Captain.*Open/);

    // Granting the captain seat to the waiting member seats them; nobody moves.
    await board.getByTestId(`roster-seat-grant-${captain.id}`).click();
    const grant = page.getByTestId('grant-seat-dialog');
    await grant.getByTestId('grant-seat-option-5007').click();
    await grant.getByTestId('grant-seat-reason').fill('Captain pick');
    await grant.getByTestId('grant-seat-confirm').click();
    await expect(grant).toHaveCount(0);
    await expect(
      board.getByTestId(`roster-seat-chip-${captain.id}`),
    ).not.toHaveText(/Open/);

    const after: SignupRow[] = await (
      await context.request.get(`${API_URL}/events/signups/?event=${eventId}`)
    ).json();
    expect(after.map((r) => r.status).sort()).toEqual([
      'approved',
      'approved',
      'approved',
    ]);
    const row = page.getByTestId(`event-signup-row-${waiting.id}`);
    await expect(
      row.getByTestId(`roster-seat-chip-${captain.id}`),
    ).toBeVisible();
    await page.screenshot({
      path: 'test-results/roster-seats-board.png',
      fullPage: false,
    });

    const fields = await signedUpFields(page, eventId);
    const signedUp = fields.find((f) => f.name.startsWith('\u2705'))!;
    expect(signedUp.name).toBe('\u2705 Signed Up (3/4)');
    expect(signedUp.value).toContain('\u00b7 Captain');
    expect(fields.map((f) => f.name)).toContain('\u{1F512} Held seats (1)');
    expect(fields.map((f) => f.value).join('\n')).not.toContain(
      'Returning coach',
    );

    // Releasing back to the line leaves the captain seat open again.
    await board.getByTestId(`roster-seat-release-${captain.id}`).click();
    const release = page.getByTestId('release-seat-dialog');
    await release.getByTestId('release-seat-reason').fill('Swap captains');
    await release.getByTestId('release-seat-confirm').click();
    await expect(release).toHaveCount(0);
    await expect(
      board.getByTestId(`roster-seat-chip-${captain.id}`),
    ).toHaveText(/Captain.*Open/);
    const released: SignupRow = await (
      await context.request.get(`${API_URL}/events/signups/${waiting.id}/`)
    ).json();
    expect(released.status).toBe('waitlisted');
  });

  test('seat board shows equal tiles and row badges share one height', async ({
    context,
    page,
  }) => {
    const eventId = await createSeatEvent(context, BOARD_TEMPLATE);
    const holdResp = await postWithCsrf(
      context,
      `${API_URL}/events/${eventId}/rosters/main/seats/`,
      { note: 'Returning coach', discord_id: null },
    );
    expect(holdResp.ok(), await holdResp.text()).toBeTruthy();
    const bulkResp = await context.request.post(
      `${API_URL}/tests/events/${eventId}/bulk-rsvp/`,
      { data: { user_pks: [5005, 5006, 5007, 5008, 5009] } },
    );
    expect(bulkResp.ok()).toBeTruthy();
    const rows: SignupRow[] = await (
      await context.request.get(`${API_URL}/events/signups/?event=${eventId}`)
    ).json();
    const captainPick = rows.find((r) => r.user === 5009)!;
    const seats: SeatRow[] = (
      await (
        await context.request.get(`${API_URL}/events/${eventId}/rosters/`)
      ).json()
    ).rosters[0].seats;
    const captain = seats.find((s) => s.kind === 'captain')!;
    const grantResp = await postWithCsrf(
      context,
      `${API_URL}/events/roster-seats/${captain.id}/grant/`,
      { signup_id: captainPick.id, reason: 'Captain pick' },
    );
    expect(grantResp.ok(), await grantResp.text()).toBeTruthy();

    await visitAndWaitForHydration(page, `/events/${eventId}`);
    await page.getByTestId('event-tab-signups').click();
    const board = page.getByTestId('roster-seats-panel');
    await expect(board.getByTestId('roster-seats-count')).toHaveText(
      '1 of 4 filled',
    );
    await expect(board.getByText('for Returning coach')).toBeVisible();
    const tiles = board.locator('[data-testid^="roster-seat-tile-"]');
    await expect(tiles).toHaveCount(4);
    expect(new Set(await heights(tiles)).size).toBe(1);

    const row = page.getByTestId(`event-signup-status-${captainPick.id}`);
    await expect(
      row.getByTestId(`roster-seat-chip-${captain.id}`),
    ).toBeVisible();
    const rowBadges = page
      .getByTestId(`event-signup-row-${captainPick.id}`)
      .locator('[data-slot="badge"]');
    expect(await rowBadges.count()).toBeGreaterThanOrEqual(3);
    expect(new Set(await heights(rowBadges)).size).toBe(1);

    await page
      .getByTestId(`event-signup-row-${captainPick.id}`)
      .screenshot({ path: 'test-results/roster-seats-row.png' });
    await board.scrollIntoViewIfNeeded();
    await page.screenshot({
      path: 'test-results/roster-seats-board-desktop.png',
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(tiles.first()).toBeVisible();
    await board.scrollIntoViewIfNeeded();
    await board.screenshot({
      path: 'test-results/roster-seats-board-phone.png',
    });
    const phoneBoxes = await tiles.evaluateAll((els) =>
      els.map((el) => el.getBoundingClientRect().x),
    );
    expect(new Set(phoneBoxes.map(Math.round)).size).toBe(1);
  });
});
