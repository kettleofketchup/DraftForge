/**
 * Maybe RSVPs on the fill list (#521): with maybe_placement=fill_list a Maybe
 * waits on the waitlist (never seated, even with a seat open) with a Maybe
 * badge, the Tentative tab stays hidden, the Discord signup post marks the row,
 * and upgrading to Sign Up keeps the same signup and seats it.
 *
 * Builds a temp event in the Events Test Org with two seats, seats one seeded
 * player over the test API, and deletes the event afterwards.
 */

import type { BrowserContext } from '@playwright/test';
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
  getEventsSeedData,
  patchWithCsrf,
  postWithCsrf,
  tempEventName,
} from '../../fixtures/events';

interface SignupRow {
  id: number;
  user: number;
  status: string;
  commitment: string;
  placement: string;
}

const SEATED_PLAYER = 5005;

let eventInfo: EventInfo;
const created = new CreatedEvents();

async function createFillListEvent(context: BrowserContext): Promise<number> {
  const resp = await postWithCsrf(
    context,
    `${API_URL}/events/?open_signups=true`,
    {
      organization: eventInfo.orgPk,
      name: tempEventName('Maybe Fill List'),
      description: 'Maybe RSVPs wait on the fill list',
      scheduled_at: new Date(Date.now() + 86400000).toISOString(),
      tournament_name: 'Maybe Fill List Tournament',
      tournament_league: eventInfo.leaguePk,
      tournament_type: 'single_elimination',
      game_type: 1,
      draft_type: 'shuffle',
      people_per_team: 5,
      number_of_teams: 2,
      max_players: 2,
      auto_approve: true,
      timezone: 'America/New_York',
    },
  );
  expect(resp.ok(), await resp.text()).toBeTruthy();
  const eventId = (await resp.json()).id as number;
  created.add(eventId);
  const patch = await patchWithCsrf(context, `${API_URL}/events/${eventId}/`, {
    maybe_placement: 'fill_list',
  });
  expect(patch.ok(), await patch.text()).toBeTruthy();
  const bulk = await context.request.post(
    `${API_URL}/tests/events/${eventId}/bulk-rsvp/`,
    { data: { user_pks: [SEATED_PLAYER] } },
  );
  expect(bulk.ok()).toBeTruthy();
  return eventId;
}

async function signups(
  context: BrowserContext,
  eventId: number,
): Promise<SignupRow[]> {
  const resp = await context.request.get(
    `${API_URL}/events/signups/?event=${eventId}`,
  );
  expect(resp.ok()).toBeTruthy();
  return resp.json();
}

test.describe('Maybe RSVPs on the fill list (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    eventInfo = await getEventsTestData(context);
    await context.close();
  });

  test.beforeEach(async ({ context }) => {
    await resetEventsData(context);
  });

  test.afterEach(async ({ browser }) => {
    await created.flush(browser);
  });

  test('a Maybe waits on the fill list and keeps its row when it signs up', async ({
    browser,
    context,
    page,
  }) => {
    test.setTimeout(60_000);
    const admin = await browser.newContext({ ignoreHTTPSErrors: true });
    await loginEventAdmin(admin);
    const eventId = await createFillListEvent(admin);

    await loginEventPlayer(context);
    const playerPk = (await getEventsSeedData(context)).users.player;
    await visitAndWaitForHydration(page, `/events/${eventId}`);
    await page.getByTestId('event-tentative-btn').click();
    await expect(page.getByTestId('event-my-signup-maybe')).toHaveText(
      'You said Maybe · on the waitlist',
      { timeout: 10000 },
    );
    await expect(page.getByTestId('event-upgrade-rsvp-btn')).toBeVisible();
    await expect(page.getByTestId('event-tab-tentative')).toHaveCount(0);

    const maybe = (await signups(context, eventId)).find(
      (s) => s.user === playerPk,
    );
    expect(maybe, 'player signup').toBeDefined();
    expect([maybe?.status, maybe?.commitment, maybe?.placement]).toEqual([
      'waitlisted',
      'maybe',
      'fill',
    ]);

    await page.getByTestId('event-tab-waitlist').click();
    const panel = page.locator('[role="tabpanel"][data-state="active"]');
    await expect(panel.getByTestId(`signup-maybe-${maybe!.id}`)).toHaveText(
      'Maybe',
    );
    await expect(panel.getByTestId(`signup-rank-${maybe!.id}`)).toHaveText(
      '#1',
    );
    await panel.screenshot({ path: 'test-results/maybe-fill-list-tab.png' });

    try {
      const preview = await postWithCsrf(
        admin,
        `${API_URL}/events/discord-preview/`,
        { kind: 'signup_post', context: { type: 'event', event_id: eventId } },
      );
      expect(preview.ok(), await preview.text()).toBeTruthy();
      const body = JSON.stringify(await preview.json());
      expect(body).toContain('*(Maybe)*');
      expect(body).not.toContain('\u2753 Maybe (');
    } finally {
      await admin.close();
    }

    await page.getByTestId('event-upgrade-rsvp-btn').click();
    await expect(page.getByTestId('event-cancel-rsvp-btn')).toBeVisible({
      timeout: 10000,
    });
    const main = (await signups(context, eventId)).find(
      (s) => s.user === playerPk,
    );
    expect(main?.id).toBe(maybe!.id);
    expect([main?.commitment, main?.placement]).toEqual(['main', 'main']);
  });
});
