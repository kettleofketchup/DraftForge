/**
 * Gated two-roster waitlist (#520): the Roster board lists each roster's fill
 * list in tier then line order, puts awaiting-sort and out-of-range members in
 * their own panels instead of ranking them, and disables Approve on them until
 * they are placed.
 *
 * Builds a temp event in the Events Test Org, gives players without a Dota
 * profile a reported MMR, sets a two-roster template over the API, and deletes
 * the profiles and the event afterwards.
 */

import type { Locator } from '@playwright/test';
import {
  expect,
  getEventsTestData,
  loginEventAdmin,
  openBoardRowMenu,
  openRosterTab,
  resetEventsData,
  test,
  visitAndWaitForHydration,
  type EventInfo,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  CreatedEvents,
  getCsrfToken,
  patchWithCsrf,
  postWithCsrf,
  tempEventName,
} from '../../fixtures/events';

const HELD_APPROVE_HINT = {
  awaiting_sort:
    'Fits more than one roster. Place them on a roster before approving.',
  out_of_range:
    "Outside every roster's skill range. Place them on a roster before approving.",
} as const;

interface SignupRow {
  id: number;
  user: number;
  status: string;
  placement: string;
  fill_tier: number | null;
  roster: number | null;
}

const band = { metric: 'dota_mmr_reported', band_size: 200, band_count: 2 };
const TEMPLATE = {
  rosters: [
    {
      key: 'upper',
      name: 'Upper',
      capacity: 1,
      gates: [{ ...band, min: 3200, max: 3400 }],
    },
    {
      key: 'lower',
      name: 'Lower',
      capacity: 1,
      gates: [{ ...band, max: 2400 }],
    },
  ],
};

// Seeded without a Dota profile. 5005 seats Lower and 5006 seats Upper; 5011
// keeps no profile, so it is out of range.
const REPORTED: Record<number, number> = {
  5005: 2000,
  5006: 3200,
  5007: 2200,
  5008: 2600,
  5009: 2800,
  5010: 3000,
  5012: 3400,
};
const PLAYERS = [5005, 5006, 5007, 5008, 5009, 5010, 5012, 5011];
const EXPECTED: Record<number, [string, number | null]> = {
  5007: ['fill', 0],
  5008: ['fill', 1],
  5009: ['awaiting_sort', null],
  5010: ['fill', 1],
  5012: ['fill', 0],
  5011: ['out_of_range', null],
};

function profileUrl(pk: number): string {
  return `${API_URL}/organizations/${eventInfo.orgPk}/users/${pk}/dota-profile`;
}

let eventInfo: EventInfo;
const created = new CreatedEvents();

test.describe('Gated waitlist badges (@cicd)', () => {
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

  test('held members are badged, not ranked, and cannot be approved', async ({
    context,
    page,
  }) => {
    for (const [pk, mmr] of Object.entries(REPORTED)) {
      const resp = await patchWithCsrf(
        context,
        `${profileUrl(Number(pk))}/update/`,
        {
          mmr,
        },
      );
      expect(resp.ok(), await resp.text()).toBeTruthy();
    }

    const createResp = await postWithCsrf(
      context,
      `${API_URL}/events/?open_signups=true`,
      {
        organization: eventInfo.orgPk,
        name: tempEventName('Gated Waitlist'),
        description: 'Two gated rosters',
        scheduled_at: new Date(Date.now() + 86400000).toISOString(),
        tournament_name: 'Gated Waitlist Tournament',
        tournament_league: eventInfo.leaguePk,
        tournament_type: 'single_elimination',
        game_type: 1,
        draft_type: 'shuffle',
        people_per_team: 5,
        number_of_teams: 2,
        max_players: 10,
        auto_approve: false,
        timezone: 'America/New_York',
      },
    );
    expect(createResp.ok()).toBeTruthy();
    const eventId = (await createResp.json()).id as number;
    created.add(eventId);

    const patchResp = await patchWithCsrf(
      context,
      `${API_URL}/events/${eventId}/`,
      { roster_template: TEMPLATE },
    );
    expect(patchResp.ok(), await patchResp.text()).toBeTruthy();

    const bulkResp = await context.request.post(
      `${API_URL}/tests/events/${eventId}/bulk-rsvp/`,
      { data: { user_pks: PLAYERS } },
    );
    expect(bulkResp.ok()).toBeTruthy();

    const rows: SignupRow[] = await (
      await context.request.get(`${API_URL}/events/signups/?event=${eventId}`)
    ).json();
    const byUser = new Map(rows.map((r) => [r.user, r]));
    for (const [pk, [placement, tier]] of Object.entries(EXPECTED)) {
      const row = byUser.get(Number(pk));
      expect(row, `signup for ${pk}`).toBeDefined();
      expect(
        [row?.status, row?.placement, row?.fill_tier],
        `user ${pk}`,
      ).toEqual(['waitlisted', placement, tier]);
    }
    const id = (pk: number) => byUser.get(pk)!.id;

    await visitAndWaitForHydration(page, `/events/${eventId}`);
    await openRosterTab(page);
    const board = page.getByTestId('roster-board');
    const rowIds = (scope: Locator) =>
      scope
        .locator('[data-testid^="event-signup-row-"]')
        .evaluateAll((els) => els.map((el) => el.getAttribute('data-testid')));
    const rowId = (pk: number) => `event-signup-row-${id(pk)}`;

    for (const key of ['upper', 'lower']) {
      await expect(board.getByTestId(`roster-main-${key}`)).toBeVisible();
      await expect(board.getByTestId(`roster-fill-${key}`)).toBeVisible();
    }
    const awaiting = board.getByTestId('roster-awaiting-panel');
    const outOfRange = board.getByTestId('roster-out-of-range-panel');
    expect(await rowIds(board.getByTestId('roster-fill-upper'))).toEqual(
      [5012, 5010].map(rowId),
    );
    expect(await rowIds(board.getByTestId('roster-fill-lower'))).toEqual(
      [5007, 5008].map(rowId),
    );
    expect(await rowIds(awaiting)).toEqual([rowId(5009)]);
    expect(await rowIds(outOfRange)).toEqual([rowId(5011)]);

    for (const [key, tier, pk] of [
      ['upper', 0, 5012],
      ['upper', 1, 5010],
      ['lower', 0, 5007],
      ['lower', 1, 5008],
    ] as const) {
      await expect(
        board
          .getByTestId(`roster-fill-tier-${key}-${tier}`)
          .getByTestId(rowId(pk)),
      ).toBeVisible();
    }
    await expect(board.getByTestId(`signup-rank-${id(5012)}`)).toHaveText('#1');
    await expect(board.getByTestId(`signup-rank-${id(5010)}`)).toHaveText('#2');
    await expect(board.getByTestId(`signup-rank-${id(5007)}`)).toHaveText('#1');
    await expect(board.getByTestId(`signup-rank-${id(5008)}`)).toHaveText('#2');
    await expect(board.locator('[data-testid^="signup-tier-"]')).toHaveCount(0);

    for (const [pk, label, holder, hold] of [
      [5009, 'Awaiting roster', awaiting, 'awaiting_sort'],
      [5011, 'Outside skill range', outOfRange, 'out_of_range'],
    ] as const) {
      await expect(board.getByTestId(`signup-rank-${id(pk)}`)).toHaveCount(0);
      await expect(
        holder.getByTestId(`signup-placement-hold-${id(pk)}`),
      ).toHaveText(label);
      const menu = await openBoardRowMenu(page, id(pk));
      await expect(
        menu
          .getByRole('menuitem')
          .and(page.getByTestId(`approve-signup-${id(pk)}`)),
      ).toBeDisabled();
      await expect(menu.getByTestId(`approve-held-hint-${id(pk)}`)).toHaveText(
        HELD_APPROVE_HINT[hold],
      );
      await page.keyboard.press('Escape');
      await expect(menu).toHaveCount(0);
    }
    const menu = await openBoardRowMenu(page, id(5012));
    await expect(
      menu
        .getByRole('menuitem')
        .and(page.getByTestId(`approve-signup-${id(5012)}`)),
    ).toBeEnabled();
    await page.keyboard.press('Escape');

    await board.screenshot({ path: 'test-results/gated-waitlist-tab.png' });
  });
});
