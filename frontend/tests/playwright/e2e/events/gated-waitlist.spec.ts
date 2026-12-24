/**
 * Gated two-roster waitlist (#520): the Waitlist tab lists each roster's fill
 * list in tier then line order, badges awaiting-sort and out-of-range members
 * instead of ranking them, and disables Approve on them until they are placed.
 *
 * Builds a temp event in the Events Test Org, gives players without a Dota
 * profile a reported MMR, sets a two-roster template over the API, and deletes
 * the profiles and the event afterwards.
 */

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
  getCsrfToken,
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
    await page.getByTestId('event-tab-waitlist').click();
    const panel = page.locator('[role="tabpanel"][data-state="active"]');

    await expect(panel.getByTestId('waitlist-group-heading')).toHaveText([
      'Upper',
      'Lower',
      'Awaiting roster',
      'Outside skill range',
    ]);
    const order = await panel
      .locator('[data-testid^="event-signup-row-"]')
      .evaluateAll((els) => els.map((el) => el.getAttribute('data-testid')));
    expect(order).toEqual(
      [5012, 5010, 5007, 5008, 5009, 5011].map(
        (pk) => `event-signup-row-${id(pk)}`,
      ),
    );

    await expect(panel.getByTestId(`signup-rank-${id(5012)}`)).toHaveText('#1');
    await expect(panel.getByTestId(`signup-rank-${id(5010)}`)).toHaveText('#2');
    await expect(panel.getByTestId(`signup-tier-${id(5010)}`)).toHaveText(
      'Tier 1',
    );
    await expect(panel.getByTestId(`signup-rank-${id(5007)}`)).toHaveText('#1');
    await expect(panel.getByTestId(`signup-rank-${id(5008)}`)).toHaveText('#2');
    await expect(panel.getByTestId(`signup-tier-${id(5012)}`)).toHaveCount(0);
    for (const [pk, label] of [
      [5009, 'Awaiting roster'],
      [5011, 'Outside skill range'],
    ] as const) {
      await expect(panel.getByTestId(`signup-rank-${id(pk)}`)).toHaveCount(0);
      await expect(
        panel.getByTestId(`signup-placement-hold-${id(pk)}`),
      ).toHaveText(label);
      await expect(
        panel.getByTestId(`approve-signup-${id(pk)}`),
      ).toBeDisabled();
    }
    await expect(panel.getByTestId(`approve-signup-${id(5012)}`)).toBeEnabled();

    await panel.getByTestId(`approve-held-hint-${id(5009)}`).hover();
    await expect(page.getByRole('tooltip')).toContainText(
      'Place them on a roster before approving.',
    );
    await panel.screenshot({ path: 'test-results/gated-waitlist-tab.png' });
  });
});
