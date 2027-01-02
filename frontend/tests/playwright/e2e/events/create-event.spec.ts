/**
 * Create Event E2E Tests
 *
 * Tests creating events (one-off and recurring) from the organization
 * Events tab using the CreateEventModal.
 *
 * Uses the dedicated Events Test Org (pk=7) infrastructure.
 */

import type { Page } from '@playwright/test';
import {
  CreatedEvents,
  expect,
  getEventsTestData,
  loginEventAdmin,
  loginEventPlayer,
  resetEventsData,
  tempEventName,
  test,
  visitAndWaitForHydration,
  type EventInfo,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';

const TAB_LABELS = {
  event: 'Event',
  tournament: 'Tournament',
  lobby: 'Lobby',
} as const;

/** Fields are split across sections; phones open them from the drawer. */
async function openTab(page: Page, tab: keyof typeof TAB_LABELS) {
  const navToggle = page.getByTestId('event-modal-nav-toggle');
  const mobile = await navToggle.isVisible();
  if (mobile) await navToggle.click();
  const trigger = page.getByTestId(`event-modal-tab-${tab}`);
  await trigger.click();
  if (mobile) {
    await expect(page.getByTestId('event-modal-sidebar')).toHaveCount(0);
    await expect(navToggle).toContainText(TAB_LABELS[tab]);
  } else {
    await expect(trigger).toHaveAttribute('data-state', 'active');
  }
}

let eventInfo: EventInfo;
const created = new CreatedEvents();
const ONE_OFF_NAME = tempEventName('One-Off Test');
const DOUBLE_ELIM_NAME = tempEventName('Double Elim Event');
const CLEAR_LEAGUE_NAME = tempEventName('Clear-League Test');
const EVENTS_PAGE_NAME = tempEventName('Events Page Test');

test.describe('Events - Create Event (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    eventInfo = await getEventsTestData(context);
    await context.close();
  });

  test.beforeEach(async ({ context, page }) => {
    await resetEventsData(context);
    await loginEventAdmin(context);
    created.track(page);
  });

  test.afterEach(async ({ browser, context }) => {
    await created.flush(browser);
    await resetEventsData(context);
  });

  test('org page shows events tab with create button', async ({ page }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();

    // Not getByRole: "Events" also matches h1 "Events Test Org" and h3s
    // "Events (N)" / "Repeating Events (N)".
    await expect(page.getByTestId('org-events-heading')).toBeVisible();
    await expect(page.getByTestId('create-event-btn')).toBeVisible();
  });

  test('non-admin cannot see create event button', async ({
    context,
    page,
  }) => {
    await loginEventPlayer(context);
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();

    await expect(page.getByTestId('org-events-heading')).toBeVisible();
    await expect(page.getByTestId('create-event-btn')).not.toBeVisible();
  });

  test('opens create event modal with form fields', async ({ page }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await expect(
      page.getByRole('heading', { name: 'Create Event' }),
    ).toBeVisible();

    await expect(page.getByTestId('event-name-input')).toBeVisible();
    await expect(page.getByTestId('event-scheduled-input')).toBeVisible();
    await openTab(page, 'tournament');
    await expect(page.getByTestId('event-tournament-name-input')).toBeVisible();
    await openTab(page, 'event');

    const recurringCheckbox = page.getByTestId('event-recurring-checkbox');
    await expect(recurringCheckbox).toBeVisible();
    await expect(recurringCheckbox).not.toBeChecked();

    await expect(page.getByTestId('event-frequency-select')).not.toBeVisible();
    await expect(page.getByTestId('event-day-select')).not.toBeVisible();
  });

  test('settings search jumps to a field in another section', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);
    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();
    await expect(page.getByTestId('event-modal-tab-event')).toHaveAttribute(
      'data-state',
      'active',
    );

    await page.getByTestId('event-modal-tab-event').focus();
    await page.keyboard.press('/');
    const search = page.getByTestId('event-modal-search');
    await expect(search).toBeFocused();
    await search.fill('team size');
    // A registry keyword: "team size" is in neither the label nor the description.
    await expect(
      page.getByTestId('event-modal-search-hit').filter({
        has: page.locator('span', { hasText: /^People Per Team$/ }),
      }),
    ).toContainText('Tournament');
    await expect(page.getByTestId('event-modal-tab-discord')).toHaveCount(0);
    await page.keyboard.press('Enter');

    await expect(
      page.getByTestId('event-modal-tab-tournament'),
    ).toHaveAttribute('data-state', 'active');
    await expect(page.getByTestId('event-people-per-team-input')).toBeFocused();
    // Enter picked the result; it must not have submitted the form.
    await expect(page.getByTestId('create-event-modal')).toBeVisible();
  });

  test('toggling recurring shows repeater fields', async ({ page }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await page.getByTestId('event-recurring-checkbox').check();

    await expect(
      page.getByRole('heading', { name: 'Create Recurring Event' }),
    ).toBeVisible();

    await expect(page.getByTestId('event-frequency-select')).toBeVisible();
    await expect(page.getByTestId('event-day-select')).toBeVisible();
    await expect(page.getByTestId('event-time-input')).toBeVisible();
    await expect(page.getByTestId('event-starts-input')).toBeVisible();
    await expect(page.getByTestId('event-generate-days-input')).toBeVisible();

    // Scheduled Date & Time is one-off only.
    await expect(page.getByTestId('event-scheduled-input')).not.toBeVisible();
  });

  test('creates a one-off event via modal', async ({ page }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await page.getByTestId('event-name-input').fill(ONE_OFF_NAME);
    await openTab(page, 'tournament');
    await page
      .getByTestId('event-tournament-name-input')
      .fill('E2E Tournament');

    await page.getByTestId('event-league-select').click();
    await page
      .getByRole('option', { name: 'Events Test League', exact: true })
      .click();

    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    const dateStr = tomorrow.toISOString().slice(0, 16); // YYYY-MM-DDTHH:mm
    await openTab(page, 'event');
    await page.getByTestId('event-scheduled-input').fill(dateStr);

    await page.getByTestId('form-dialog-submit').click();

    await expect(
      page.getByRole('heading', { name: 'Create Event' }),
    ).not.toBeVisible({ timeout: 10000 });
    await expect(page.getByText(ONE_OFF_NAME).first()).toBeVisible({
      timeout: 10000,
    });
  });

  test('creates an event from the events page', async ({ page }) => {
    await visitAndWaitForHydration(
      page,
      `/events?organization=${eventInfo.orgPk}`,
    );
    await page.getByTestId('create-event-btn').click();

    await page.getByTestId('event-name-input').fill(EVENTS_PAGE_NAME);
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    await page
      .getByTestId('event-scheduled-input')
      .fill(tomorrow.toISOString().slice(0, 16));
    await openTab(page, 'tournament');
    await page
      .getByTestId('event-tournament-name-input')
      .fill('E2E Tournament');

    const [response] = await Promise.all([
      page.waitForResponse(
        (r) =>
          new URL(r.url()).pathname === '/api/events/' &&
          r.request().method() === 'POST',
      ),
      page.getByTestId('form-dialog-submit').click(),
    ]);
    expect(response.status()).toBe(201);
    const event: { id: number; organization: number } = await response.json();
    expect(event.organization).toBe(eventInfo.orgPk);

    await expect(page.getByTestId('create-event-modal')).toHaveCount(0);
    await expect(page.getByTestId(`event-card-${event.id}`)).toContainText(
      EVENTS_PAGE_NAME,
    );
  });

  test('creates event with double elimination bracket type', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await page.getByTestId('event-name-input').fill(DOUBLE_ELIM_NAME);
    await openTab(page, 'tournament');
    await page.getByTestId('event-tournament-name-input').fill('DE Tournament');

    await page.getByTestId('event-league-select').click();
    await page
      .getByRole('option', { name: 'Events Test League', exact: true })
      .click();

    await page.getByTestId('event-bracket-select').click();
    await page.getByRole('option', { name: 'Double Elimination' }).click();

    await openTab(page, 'event');
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    await page
      .getByTestId('event-scheduled-input')
      .fill(tomorrow.toISOString().slice(0, 16));

    await page.getByTestId('form-dialog-submit').click();

    await expect(
      page.getByRole('heading', { name: 'Create Event' }),
    ).not.toBeVisible({ timeout: 10000 });
    const resp = await page.request.get(
      `${API_URL}/events/?organization=${eventInfo.orgPk}`,
    );
    expect(resp.ok()).toBeTruthy();
    const events = await resp.json();
    const event = events.find(
      (e: { name: string }) => e.name === DOUBLE_ELIM_NAME,
    );
    expect(event).toBeTruthy();
    expect(event.tournament_type).toBe('double_elimination');
  });

  test('switching game to Deadlock updates people per team', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await openTab(page, 'tournament');

    await expect(page.getByTestId('event-people-per-team-input')).toHaveValue(
      '5',
    );

    await page.getByTestId('event-game-select').click();
    await page.getByRole('option', { name: 'Deadlock' }).click();

    await expect(page.getByTestId('event-people-per-team-input')).toHaveValue(
      '6',
    );

    await page.getByTestId('event-game-select').click();
    await page.getByRole('option', { name: 'Dota 2' }).click();

    await expect(page.getByTestId('event-people-per-team-input')).toHaveValue(
      '5',
    );
  });

  test('max teams and people per team can be cleared and retyped', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);
    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();
    await openTab(page, 'tournament');

    const maxTeams = page.getByTestId('event-max-teams-input');
    const unlimited = page.getByTestId('event-unlimited-checkbox');
    if (await unlimited.isChecked()) await unlimited.uncheck();
    await expect(maxTeams).toBeEnabled();

    await maxTeams.click();
    await maxTeams.press('ControlOrMeta+a');
    await maxTeams.press('Backspace');
    await expect(maxTeams).toHaveValue('');
    await expect(maxTeams).toBeEnabled();
    await expect(unlimited).not.toBeChecked();

    await maxTeams.pressSequentially('16');
    await expect(maxTeams).toHaveValue('16');
    await maxTeams.blur();
    await expect(maxTeams).toHaveValue('16');
    await expect(unlimited).not.toBeChecked();

    const people = page.getByTestId('event-people-per-team-input');
    await people.click();
    await people.press('ControlOrMeta+a');
    await people.press('Backspace');
    await expect(people).toHaveValue('');
    await people.pressSequentially('3');
    await expect(people).toHaveValue('3');
  });

  test('league combobox: search filters and selects on create', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);
    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await openTab(page, 'tournament');

    const trigger = page.getByTestId('event-league-select');
    await trigger.click();

    await page.getByTestId('event-league-search').fill('Eve');

    await page.getByTestId(`event-league-option-${eventInfo.leaguePk}`).click();

    await expect(trigger).toContainText('Events Test League');
  });

  test('league combobox: clear selection on create submits null', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);
    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await openTab(page, 'tournament');
    await page.getByTestId('event-league-select').click();
    await page.getByTestId(`event-league-option-${eventInfo.leaguePk}`).click();

    await page.getByTestId('event-league-select').click();
    await page.getByTestId('event-league-clear').click();

    await expect(page.getByTestId('event-league-select')).toContainText(
      /select league/i,
    );

    await page
      .getByTestId('event-tournament-name-input')
      .fill('E2E Tournament');
    await openTab(page, 'event');
    await page.getByTestId('event-name-input').fill(CLEAR_LEAGUE_NAME);
    const tomorrow = new Date();
    tomorrow.setDate(tomorrow.getDate() + 1);
    await page
      .getByTestId('event-scheduled-input')
      .fill(tomorrow.toISOString().slice(0, 16));

    const createRespPromise = page.waitForResponse(
      (resp) =>
        resp.url().includes('/api/events') &&
        resp.request().method() === 'POST',
    );
    await page.getByTestId('form-dialog-submit').click();
    const createResp = await createRespPromise;
    expect(createResp.status()).toBe(201);

    const body = createResp.request().postDataJSON();
    expect(body.tournament_league ?? null).toBeNull();
  });

  test('league combobox: mobile renders a Select fallback with clear sentinel', async ({
    page,
  }) => {
    // Open organization sections through the phone drawer.
    await page.setViewportSize({ width: 375, height: 812 }); // iPhone 13-ish

    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-section-launcher').click();
    await page.getByTestId('org-section-mobile-events').click();
    await page.getByTestId('create-event-btn').click();
    await openTab(page, 'tournament');

    const trigger = page.getByTestId('event-league-select');

    // Mobile branch uses shadcn Select — there should be no cmdk search input.
    await trigger.click();
    await expect(page.getByTestId('event-league-search')).toHaveCount(0);

    // The "— No league —" sentinel should round-trip to null in the form.
    await page.getByTestId('event-league-clear').click();
    await expect(trigger).toContainText(/select league/i);

    await trigger.click();
    await page.getByTestId(`event-league-option-${eventInfo.leaguePk}`).click();
    await expect(trigger).toContainText('Events Test League');
  });

  test('creates a recurring event (event repeater) via modal', async ({
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${eventInfo.orgPk}`);

    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('create-event-btn').click();

    await page.getByTestId('event-name-input').fill('E2E Weekly Recurring');
    await openTab(page, 'tournament');
    await page
      .getByTestId('event-tournament-name-input')
      .fill('E2E Recurring Tourney');

    await page.getByTestId('event-league-select').click();
    await page
      .getByRole('option', { name: 'Events Test League', exact: true })
      .click();

    await openTab(page, 'event');
    await page.getByTestId('event-recurring-checkbox').check();
    await expect(
      page.getByRole('heading', { name: 'Create Recurring Event' }),
    ).toBeVisible();

    await page.getByTestId('event-frequency-select').click();
    await page.getByRole('option', { name: 'Weekly' }).click();

    await page.getByTestId('event-day-select').click();
    await page.getByRole('option', { name: 'Wednesday' }).click();

    await page.getByTestId('event-time-input').fill('19:00');

    const today = new Date().toISOString().slice(0, 10);
    await page.getByTestId('event-starts-input').fill(today);

    await page.getByTestId('form-dialog-submit').click();

    await expect(
      page.getByRole('heading', { name: 'Create Recurring Event' }),
    ).not.toBeVisible({ timeout: 10000 });

    const resp = await page.request.get(
      `${API_URL}/events/repeaters/?organization=${eventInfo.orgPk}`,
    );
    expect(resp.ok()).toBeTruthy();
    const repeaters = await resp.json();
    const repeater = repeaters.find(
      (r: { name: string }) => r.name === 'E2E Weekly Recurring',
    );
    expect(repeater).toBeTruthy();
    expect(repeater.frequency).toBe('weekly');
    expect(repeater.day_of_week).toBe(3); // Wednesday
  });
});
