/**
 * The "My events" panel on the home page: next steps, Edit/Create entries and who sees it.
 *
 * Uses the Auth Matrix org, which has no events of its own, so every row here is one this file made.
 */

import type { Browser, BrowserContext, Locator, Page } from '@playwright/test';
import { findOverflow } from '../../../../scripts/find-overflow';
import {
  CreatedEvents,
  expect,
  loginAuthMatrixLeagueStaff,
  loginAuthMatrixOrgAdmin,
  loginAuthMatrixOrgMember,
  postWithCsrf,
  tempEventName,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';

const AUTH_MATRIX_ORG_PK = 8;
const AUTH_MATRIX_LEAGUE_PK = 9;
const MANAGED_PATH = '/api/events/managed/';

const created = new CreatedEvents();

async function createEvent(
  context: BrowserContext,
  name: string,
): Promise<number> {
  const resp = await postWithCsrf(context, `${API_URL}/events/`, {
    organization: AUTH_MATRIX_ORG_PK,
    name,
    scheduled_at: new Date(Date.now() + 86_400_000).toISOString(),
    tournament_name: 'E2E Home Tournament',
    tournament_league: AUTH_MATRIX_LEAGUE_PK,
    tournament_type: 'single_elimination',
    game_type: 1,
  });
  expect(resp.status(), await resp.text()).toBe(201);
  const { id }: { id: number } = await resp.json();
  created.add(id);
  return id;
}

/** Removes active events an aborted earlier run left in the org. */
async function removeLeftovers(
  browser: Browser,
  context: BrowserContext,
): Promise<void> {
  const resp = await context.request.get(
    `${API_URL}/events/?organization=${AUTH_MATRIX_ORG_PK}&states=upcoming,signups_open,roll_call,in_progress`,
  );
  expect(resp.ok(), await resp.text()).toBe(true);
  const events: { id: number }[] = await resp.json();
  for (const { id } of events) created.add(id);
  await created.flush(browser);
}

const row = (page: Page, id: number): Locator =>
  page.getByTestId(`my-events-row-${id}`);
const nextStep = (page: Page, id: number): Locator =>
  page.getByTestId(`my-events-next-${id}`);

async function markDocument(page: Page): Promise<void> {
  await page.evaluate(() => {
    (window as unknown as { __noReload?: boolean }).__noReload = true;
  });
}

async function expectSameDocument(page: Page): Promise<void> {
  expect(
    await page.evaluate(
      () => (window as unknown as { __noReload?: boolean }).__noReload,
    ),
  ).toBe(true);
}

/** Opens `/`, waits until the viewer is known, and returns the managed requests it made. */
async function visitHomeWithoutPanel(page: Page): Promise<string[]> {
  const managed: string[] = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === MANAGED_PATH) {
      managed.push(request.url());
    }
  });
  const currentUser = page.waitForResponse((resp) =>
    /\/api\/current_user\/?$/.test(new URL(resp.url()).pathname),
  );
  await visitAndWaitForHydration(page, '/');
  await (await currentUser).finished();
  await expect(page.locator('h1')).toBeVisible();
  await page.waitForLoadState('networkidle');
  return managed;
}

test.describe('Home My events (@cicd)', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeEach(async ({ browser, context, page }) => {
    await loginAuthMatrixOrgAdmin(context);
    await removeLeftovers(browser, context);
    created.track(page);
  });

  test.afterEach(async ({ browser }) => {
    await created.flush(browser);
  });

  test('staff take an event from Open Signups to roll call', async ({
    context,
    page,
  }) => {
    const id = await createEvent(context, tempEventName('Home Steps'));
    await visitAndWaitForHydration(page, '/');
    await markDocument(page);

    await expect(nextStep(page, id)).toHaveText('Open Signups');
    await nextStep(page, id).click();
    await expect(nextStep(page, id)).toHaveText('Start Roll Call');

    await nextStep(page, id).click();
    await page.getByTestId('event-rollcall-dialog-confirm').click();
    await expect(page).toHaveURL(new RegExp(`/rollcall/${id}$`));

    await page.goBack();
    await expect(nextStep(page, id)).toHaveText('Open Roll Call');
    await expectSameDocument(page);
  });

  test('an action on the event page shows on the home page', async ({
    context,
    page,
  }) => {
    const name = tempEventName('Home Sync');
    const id = await createEvent(context, name);
    await visitAndWaitForHydration(page, '/');
    await markDocument(page);

    await expect(nextStep(page, id)).toHaveText('Open Signups');
    await row(page, id).getByRole('link', { name, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/events/${id}`));
    await page.getByTestId('event-open-signups-btn').click();
    await expect(page.getByTestId('event-start-rollcall-btn')).toBeVisible();

    await page
      .getByTestId('nav-root')
      .locator('a[href="/"]')
      .filter({ visible: true })
      .first()
      .click();
    await expect(nextStep(page, id)).toHaveText('Start Roll Call');
    await expectSameDocument(page);
  });

  test('the empty state creates an event', async ({ page }) => {
    const name = tempEventName('Home Created');
    await visitAndWaitForHydration(page, '/');
    await expect(page.getByTestId('my-events-empty')).toBeVisible();

    await page.getByTestId('my-events-create').click();
    await page.getByTestId('event-name-input').fill(name);
    await page
      .getByTestId('event-scheduled-input')
      .fill(new Date(Date.now() + 86_400_000).toISOString().slice(0, 16));
    await page.getByTestId('event-modal-tab-tournament').click();
    await page
      .getByTestId('event-tournament-name-input')
      .fill('E2E Home Tournament');
    await page.getByTestId('form-dialog-submit').click();

    await expect(page.getByTestId('create-event-modal')).toHaveCount(0);
    await expect(
      page.getByTestId('my-events-panel').getByRole('link', {
        name,
        exact: true,
      }),
    ).toBeVisible();
    await expect(page.getByTestId('my-events-empty')).toHaveCount(0);
  });

  test('a member without a role has no panel and sends no request', async ({
    context,
    page,
  }) => {
    await createEvent(context, tempEventName('Home Member'));
    await loginAuthMatrixOrgMember(context);
    const managed = await visitHomeWithoutPanel(page);
    await expect(page.getByTestId('my-events-panel')).toHaveCount(0);
    expect(managed).toEqual([]);
  });

  test('a visitor has no panel and sends no request', async ({
    context,
    page,
  }) => {
    await createEvent(context, tempEventName('Home Visitor'));
    await context.clearCookies();
    const managed = await visitHomeWithoutPanel(page);
    await expect(page.getByTestId('my-events-panel')).toHaveCount(0);
    expect(managed).toEqual([]);
  });

  test('long names fit a phone and the next step works by keyboard', async ({
    context,
    page,
  }) => {
    const longOrg = 'M'.repeat(60);
    const id = await createEvent(context, 'W'.repeat(60));
    await page.route(`**${MANAGED_PATH}`, async (route) => {
      const response = await route.fetch();
      const body: { events: { organization_name: string }[] } =
        await response.json();
      for (const event of body.events) event.organization_name = longOrg;
      await route.fulfill({ response, json: body });
    });
    await page.setViewportSize({ width: 375, height: 667 });
    await visitAndWaitForHydration(page, '/');
    await expect(row(page, id)).toContainText(longOrg);

    expect(await page.evaluate(findOverflow)).toEqual([]);
    expect(
      await page.evaluate(() => {
        window.scrollTo(1000, 0);
        return window.scrollX;
      }),
    ).toBe(0);

    await nextStep(page, id).click();
    const button = nextStep(page, id);
    await expect(button).toHaveText('Start Roll Call');

    await page.getByTestId(`my-events-edit-${id}`).focus();
    await page.keyboard.press('Tab');
    await expect(button).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(
      page.getByTestId('event-rollcall-dialog-confirm'),
    ).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('event-rollcall-dialog-confirm')).toHaveCount(
      0,
    );
    await expect(button).toBeFocused();
  });

  test('league staff see their league event without Edit', async ({
    context,
    page,
  }) => {
    const id = await createEvent(context, tempEventName('Home League'));
    await loginAuthMatrixLeagueStaff(context);
    await visitAndWaitForHydration(page, '/');
    await expect(nextStep(page, id)).toHaveText('Open Signups');
    await expect(page.getByTestId(`my-events-edit-${id}`)).toHaveCount(0);
  });
});
