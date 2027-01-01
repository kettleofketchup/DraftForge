/**
 * Roster board (#526): the Roster tab shows each roster's Main and Waitlist
 * columns, fill tiers and the Awaiting sort / Out of range panels; staff place
 * from the row's Sort / Place button; roll call leaves out-of-range members out.
 *
 * Builds temp events in the Events Test Org with two gated rosters, gives
 * players without a Dota profile a reported MMR, and deletes the profiles and
 * events afterwards. Uses players other than gated-waitlist.spec.ts so the two
 * files can run side by side.
 */

import type { BrowserContext, Locator, Page } from '@playwright/test';
import {
  expect,
  getEventsTestData,
  loginEventAdmin,
  loginEventPlayer,
  resetEventsData,
  test,
  visitAndWaitForHydration,
  type EventInfo,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  CreatedEvents,
  getCsrfToken,
  openBoardRowMenu,
  openRosterTab,
  patchWithCsrf,
  postWithCsrf,
  tempEventName,
} from '../../fixtures/events';

interface SignupRow {
  id: number;
  user: number;
  status: string;
  placement: string;
  fill_tier: number | null;
}

const band = { metric: 'dota_mmr_reported', band_size: 200, band_count: 2 };
const UPPER = {
  key: 'upper',
  name: 'Upper',
  capacity: 1,
  gates: [{ ...band, min: 3200, max: 3400 }],
};
const LOWER = {
  key: 'lower',
  name: 'Lower',
  capacity: 1,
  gates: [{ ...band, max: 2400 }],
};
const TEMPLATE = { rosters: [UPPER, LOWER] };
const SEAT_TEMPLATE = {
  rosters: [
    {
      ...UPPER,
      capacity: 2,
      special_seats: [{ kind: 'reserved', count: 1, label: 'Sponsor' }],
    },
    LOWER,
  ],
};

// 5013 seats Lower, 5014 seats Upper; 5011 has no profile, so out of range.
const REPORTED: Record<number, number> = {
  5013: 2000,
  5014: 3200,
  5015: 2200,
  5017: 2600,
  5018: 2800,
  5019: 3000,
  5020: 3400,
};
const PLAYERS = [5013, 5014, 5015, 5017, 5018, 5019, 5020, 5011];
const EXPECTED: Record<number, [string, number | null]> = {
  5015: ['fill', 0],
  5017: ['fill', 1],
  5018: ['awaiting_sort', null],
  5019: ['fill', 1],
  5020: ['fill', 0],
  5011: ['out_of_range', null],
};
const ROW = '[data-testid^="board-row-"]:not([data-testid^="board-row-menu-"])';

let eventInfo: EventInfo;
const created = new CreatedEvents();

function profileUrl(pk: number): string {
  return `${API_URL}/organizations/${eventInfo.orgPk}/users/${pk}/dota-profile`;
}

async function signups(
  context: BrowserContext,
  eventId: number,
): Promise<Map<number, SignupRow>> {
  const rows: SignupRow[] = await (
    await context.request.get(`${API_URL}/events/signups/?event=${eventId}`)
  ).json();
  return new Map(rows.map((r) => [r.user, r]));
}

/** A temp gated event with `players` bulk-signed up; returns signup ids by user. */
async function gatedEvent(
  context: BrowserContext,
  template: object,
  players: number[],
): Promise<{ eventId: number; id: (pk: number) => number }> {
  const createResp = await postWithCsrf(
    context,
    `${API_URL}/events/?open_signups=true`,
    {
      organization: eventInfo.orgPk,
      name: tempEventName('Roster Board'),
      description: 'Two gated rosters',
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      tournament_name: 'Roster Board Tournament',
      tournament_league: eventInfo.leaguePk,
      tournament_type: 'single_elimination',
      game_type: 1,
      draft_type: 'shuffle',
      people_per_team: 5,
      number_of_teams: 2,
      max_players: 10,
      auto_approve: true,
      timezone: 'America/New_York',
    },
  );
  expect(createResp.ok(), await createResp.text()).toBeTruthy();
  const eventId = (await createResp.json()).id as number;
  created.add(eventId);

  const patchResp = await patchWithCsrf(
    context,
    `${API_URL}/events/${eventId}/`,
    { roster_template: template },
  );
  expect(patchResp.ok(), await patchResp.text()).toBeTruthy();

  const bulkResp = await context.request.post(
    `${API_URL}/tests/events/${eventId}/bulk-rsvp/`,
    { data: { user_pks: players } },
  );
  expect(bulkResp.ok(), await bulkResp.text()).toBeTruthy();

  const byUser = await signups(context, eventId);
  for (const pk of players) {
    const expected = EXPECTED[pk];
    if (!expected) continue;
    const row = byUser.get(pk);
    expect(row, `signup for ${pk}`).toBeDefined();
    expect([row?.status, row?.placement, row?.fill_tier], `user ${pk}`).toEqual(
      ['waitlisted', ...expected],
    );
  }
  return { eventId, id: (pk: number) => byUser.get(pk)!.id };
}

async function openBoard(page: Page, eventId: number): Promise<void> {
  await visitAndWaitForHydration(page, `/events/${eventId}`);
  await openRosterTab(page);
}

async function rowHeights(column: Locator): Promise<number[]> {
  return column
    .locator(ROW)
    .evaluateAll((els) =>
      els.map((el) => Math.round(el.getBoundingClientRect().height)),
    );
}

async function top(locator: Locator): Promise<number> {
  const box = await locator.boundingBox();
  expect(box).not.toBeNull();
  return box!.y;
}

test.describe('Roster board (@cicd)', () => {
  // The tests share the players' reported-MMR profiles, so they run in order.
  test.describe.configure({ mode: 'default' });

  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    eventInfo = await getEventsTestData(context);
    await context.close();
  });

  test.beforeEach(async ({ context }) => {
    await resetEventsData(context);
    await loginEventAdmin(context);
    for (const [pk, mmr] of Object.entries(REPORTED)) {
      const resp = await patchWithCsrf(
        context,
        `${profileUrl(Number(pk))}/update/`,
        { mmr },
      );
      expect(resp.ok(), await resp.text()).toBeTruthy();
    }
  });

  test.afterEach(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      await loginEventAdmin(context);
      const csrf = await getCsrfToken(context);
      for (const pk of Object.keys(REPORTED)) {
        const resp = await context.request.delete(
          `${profileUrl(Number(pk))}/delete/`,
          { headers: { 'X-CSRFToken': csrf } },
        );
        expect([204, 200, 404]).toContain(resp.status());
      }
    } finally {
      await context.close();
    }
    await created.flush(browser);
  });

  test('staff sees columns, tiers and holding panels', async ({
    context,
    page,
  }) => {
    const { eventId, id } = await gatedEvent(context, SEAT_TEMPLATE, PLAYERS);
    await openBoard(page, eventId);

    const upperMain = page.getByTestId('roster-main-upper');
    const lowerMain = page.getByTestId('roster-main-lower');
    await expect(upperMain.getByRole('heading', { level: 3 })).toHaveText(
      'Upper',
    );
    await expect(upperMain.locator(ROW)).toHaveCount(1);
    await expect(upperMain.getByTestId(`board-row-${id(5014)}`)).toBeVisible();
    await expect(lowerMain.getByTestId(`board-row-${id(5013)}`)).toBeVisible();
    await expect(page.getByTestId('roster-main-count-lower')).toHaveText(
      '1/1 · 0 open',
    );
    await expect(
      upperMain.locator('[data-testid^="roster-seat-tile-"]'),
    ).toHaveCount(1);
    await expect(upperMain.getByTestId('roster-seats-count')).toHaveText(
      '0 of 1 filled',
    );

    for (const [key, tier0, tier1] of [
      ['upper', 5020, 5019],
      ['lower', 5015, 5017],
    ] as const) {
      const fill = page.getByTestId(`roster-fill-${key}`);
      await expect(page.getByTestId(`roster-fill-count-${key}`)).toHaveText(
        '2',
      );
      const t0 = fill.getByTestId(`roster-fill-tier-${key}-0`);
      const t1 = fill.getByTestId(`roster-fill-tier-${key}-1`);
      await expect(t0.getByRole('heading')).toHaveText('+0');
      await expect(t1.getByRole('heading')).toHaveText('+1');
      await expect(t0.getByTestId(`board-row-${id(tier0)}`)).toBeVisible();
      await expect(t1.getByTestId(`board-row-${id(tier1)}`)).toBeVisible();
      await expect(fill.getByTestId(`signup-rank-${id(tier0)}`)).toHaveText(
        '#1',
      );
      await expect(fill.getByTestId(`signup-rank-${id(tier1)}`)).toHaveText(
        '#2',
      );
    }

    const awaiting = page.getByTestId('roster-awaiting-panel');
    const outOfRange = page.getByTestId('roster-out-of-range-panel');
    await expect(page.getByTestId('roster-awaiting-count')).toHaveText('1');
    await expect(page.getByTestId('roster-out-of-range-count')).toHaveText('1');
    await expect(awaiting.getByTestId(`board-row-${id(5018)}`)).toBeVisible();
    await expect(outOfRange.getByTestId(`board-row-${id(5011)}`)).toBeVisible();
    await expect(page.getByTestId('event-tab-roster')).toHaveText('Roster (8)');

    // Held members cannot be approved from the menu.
    const menu = await openBoardRowMenu(page, id(5011));
    await expect(
      menu
        .getByRole('menuitem')
        .and(page.getByTestId(`approve-signup-${id(5011)}`)),
    ).toBeDisabled();
    await page.keyboard.press('Escape');

    await page.screenshot({
      path: 'test-results/events-rosters-staff.png',
      fullPage: true,
    });
  });

  test('member sees the board without actions', async ({ context, page }) => {
    const { eventId, id } = await gatedEvent(context, SEAT_TEMPLATE, PLAYERS);
    await loginEventPlayer(context);
    await openBoard(page, eventId);

    await expect(page.getByTestId('roster-main-upper')).toBeVisible();
    await expect(
      page
        .getByTestId('roster-fill-tier-lower-1')
        .getByTestId(`board-row-${id(5017)}`),
    ).toBeVisible();
    await expect(page.getByTestId('roster-awaiting-panel')).toBeVisible();
    await expect(page.getByTestId('roster-out-of-range-panel')).toBeVisible();
    await expect(page.locator('[data-testid^="board-row-menu-"]')).toHaveCount(
      0,
    );
    await expect(page.locator('[data-testid^="board-place-"]')).toHaveCount(0);
    await expect(
      page.locator('[data-testid^="roster-seat-grant-"]'),
    ).toHaveCount(0);
    await expect(page.getByTestId('roster-seat-hold-upper')).toHaveCount(0);
  });

  test('staff grants a seat from awaiting sort', async ({ context, page }) => {
    const { eventId, id } = await gatedEvent(context, SEAT_TEMPLATE, PLAYERS);
    await openBoard(page, eventId);
    const signupId = id(5018);

    await page
      .getByTestId('roster-awaiting-panel')
      .getByTestId(`board-place-${signupId}`)
      .click();
    const grant = page.getByTestId('grant-seat-dialog');
    await expect(grant).toContainText('Grant Sponsor seat');
    await expect(grant.getByTestId('grant-seat-picked')).not.toBeEmpty();
    await grant.getByTestId('grant-seat-reason').fill('Sponsor pick');
    await grant.getByTestId('grant-seat-confirm').click();
    await expect(grant).toHaveCount(0);

    await expect(
      page
        .getByTestId('roster-main-upper')
        .getByTestId(`board-row-${signupId}`),
    ).toBeVisible();
    await expect(page.getByTestId('roster-awaiting-panel')).toHaveCount(0);
    await expect(
      page.getByTestId('roster-main-upper').getByTestId('roster-seats-count'),
    ).toHaveText('1 of 1 filled');

    const row = (await signups(context, eventId)).get(5018)!;
    expect([row.status, row.placement]).toEqual(['approved', 'main']);
  });

  test('sort is disabled without special seats', async ({ context, page }) => {
    const { eventId, id } = await gatedEvent(
      context,
      TEMPLATE,
      [5013, 5014, 5018],
    );
    await openBoard(page, eventId);

    const place = page
      .getByTestId('roster-awaiting-panel')
      .getByTestId(`board-place-${id(5018)}`);
    await expect(place).toBeDisabled();
  });

  test('rows in a column share one height and columns stack on mobile', async ({
    context,
    page,
  }) => {
    const { eventId } = await gatedEvent(context, SEAT_TEMPLATE, PLAYERS);
    await openBoard(page, eventId);

    const fill = page.getByTestId('roster-fill-lower');
    await expect(fill.locator(ROW)).toHaveCount(2);
    const desktop = await rowHeights(fill);
    expect(new Set(desktop).size).toBe(1);
    expect(desktop[0]).toBe(56);
    expect(await top(page.getByTestId('roster-main-upper'))).toBe(
      await top(page.getByTestId('roster-fill-upper')),
    );

    await page.setViewportSize({ width: 390, height: 844 });
    await expect(fill.locator(ROW).first()).toBeVisible();
    const phone = await rowHeights(fill);
    expect(phone).toEqual(desktop);
    expect(await top(page.getByTestId('roster-main-upper'))).toBeLessThan(
      await top(page.getByTestId('roster-fill-upper')),
    );
    const overflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
    await page.screenshot({
      path: 'test-results/events-rosters-phone.png',
      fullPage: true,
    });
  });

  test('roll call skips out-of-range members', async ({ context, page }) => {
    const { eventId, id } = await gatedEvent(
      context,
      TEMPLATE,
      [5013, 5015, 5011],
    );
    const before = await signups(context, eventId);
    expect(before.get(5013)?.status).toBe('approved');

    await visitAndWaitForHydration(page, `/events/${eventId}`);
    await page.getByTestId('event-start-rollcall-btn').click();
    await page
      .getByRole('alertdialog')
      .getByRole('button', { name: /start roll call/i })
      .click();
    await page.waitForURL(/\/rollcall\//);

    await expect(page.getByTestId(`rollcall-row-${id(5013)}`)).toBeVisible();
    await expect(page.getByTestId(`rollcall-row-${id(5015)}`)).toBeVisible();
    await expect(page.getByTestId(`rollcall-row-${id(5011)}`)).toHaveCount(0);
    expect((await signups(context, eventId)).get(5011)?.placement).toBe(
      'out_of_range',
    );
  });
});
