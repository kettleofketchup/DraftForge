/**
 * Roster configuration (#525): the owner builds a two-roster gated template
 * in the Rosters section of the org defaults, a series and an event, and sees
 * it saved and applied: a new event starts from the org defaults, a one-off
 * series event starts from the series, and the event's rosters are rebuilt.
 *
 * Uses the isolated "Roster Config Org" (backend tests.data.roster_config),
 * reset before each test.
 */

import type { BrowserContext, Locator, Page } from '@playwright/test';
import { expect, test, visitAndWaitForHydration } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import {
  resetRosterConfigData,
  type RosterConfigData,
} from '../../fixtures/roster-config';

test.describe.configure({ mode: 'serial' });

const TEMPLATE = {
  rosters: [
    {
      name: 'High',
      capacity: 8,
      gates: [
        {
          metric: 'dota_mmr_reported',
          unit: 'mmr',
          min: 4000,
          max: null,
          band_size: 500,
          band_count: 1,
          on_missing: 'out_of_range',
        },
      ],
      special_seats: [
        {
          kind: 'captain',
          count: 2,
          label: '',
          role_id: null,
          fill_mode: 'staff_grant',
          maybe_allowed: false,
        },
      ],
    },
    {
      name: 'Low',
      capacity: 6,
      gates: [
        {
          metric: 'dota_mmr_reported',
          unit: 'mmr',
          min: null,
          max: 3999,
          band_size: 500,
          band_count: 0,
          on_missing: 'last_tier',
        },
      ],
      special_seats: [],
    },
  ],
};

let data: RosterConfigData;

async function choose(scope: Locator, trigger: string, option: string) {
  await scope.getByTestId(trigger).click();
  await scope.page().getByTestId(option).click();
}

/** Builds TEMPLATE in the open Rosters section. */
async function fillTemplate(scope: Locator) {
  await scope.getByTestId('roster-mode-custom').click();
  await scope.getByTestId('roster-0-name').fill('High');
  await scope.getByTestId('roster-0-capacity').fill('8');
  await scope.getByTestId('roster-0-gate-add').click();
  await choose(
    scope,
    'roster-0-gate-0-metric',
    'roster-0-gate-0-metric-dota_mmr_reported',
  );
  await scope.getByTestId('roster-0-gate-0-unit').fill('mmr');
  await scope.getByTestId('roster-0-gate-0-min').fill('4000');
  await scope.getByTestId('roster-0-gate-0-band-count').fill('1');
  await scope.getByTestId('roster-0-seat-add').click();
  await choose(scope, 'roster-0-seat-0-kind', 'roster-0-seat-0-kind-captain');
  await scope.getByTestId('roster-0-seat-0-count').fill('2');

  await scope.getByTestId('roster-add').click();
  await scope.getByTestId('roster-1-name').fill('Low');
  await scope.getByTestId('roster-1-capacity').fill('6');
  await scope.getByTestId('roster-1-gate-add').click();
  await choose(
    scope,
    'roster-1-gate-0-metric',
    'roster-1-gate-0-metric-dota_mmr_reported',
  );
  await scope.getByTestId('roster-1-gate-0-unit').fill('mmr');
  await scope.getByTestId('roster-1-gate-0-max').fill('3999');
  await choose(
    scope,
    'roster-1-gate-0-on-missing',
    'roster-1-gate-0-on-missing-last_tier',
  );
  await scope.getByTestId('roster-1-name').click();
  await choose(scope, 'roster-multi-fit', 'roster-multi-fit-first_roster');
}

async function expectTemplateShown(scope: Locator, maxPlayers: string) {
  await expect(scope.getByTestId('roster-mode-custom')).toHaveAttribute(
    'data-state',
    'checked',
  );
  await expect(scope.getByTestId('roster-0-name')).toHaveValue('High');
  await expect(scope.getByTestId('roster-1-name')).toHaveValue('Low');
  await expect(scope.getByTestId('roster-0-gate-0-min')).toHaveValue('4000');
  await expect(scope.getByTestId('roster-0-seat-total')).toHaveText(
    'Special seats: 2 of 8',
  );
  await expect(scope.getByTestId('roster-multi-fit')).toContainText(
    'first roster',
  );
  await expect(
    scope.getByTestId(/^(roster|org-defaults)-max-players-input$/),
  ).toHaveValue(maxPlayers);
}

function expectSavedTemplate(body: Record<string, unknown>) {
  expect(body).toMatchObject({
    roster_template: TEMPLATE,
    multi_roster_fit: 'first_roster',
    max_players: 14,
  });
}

async function getJson(context: BrowserContext, path: string) {
  const resp = await context.request.get(`${API_URL}${path}`);
  expect(resp.ok()).toBeTruthy();
  return resp.json();
}

async function openTab(page: Page, prefix: string, tab: string) {
  const trigger = page.getByTestId(`${prefix}-tab-${tab}`);
  await trigger.click();
  await expect(trigger).toHaveAttribute('data-state', 'active');
}

test.describe('Roster configuration (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    data = await resetRosterConfigData(context);
    await loginAsUser(context, data.owner_pk);
  });

  test('org defaults save a two-roster template that new events start from', async ({
    context,
    page,
  }) => {
    await visitAndWaitForHydration(page, `/organizations/${data.org_pk}`);
    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('org-settings-button').click();
    const settings = page.getByTestId('org-settings-modal');
    await expect(settings).toBeVisible();
    await openTab(page, 'org-settings', 'defaults-rosters');
    await fillTemplate(settings);
    await page.getByTestId('org-settings-save').click();
    await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0, {
      timeout: 10000,
    });
    expectSavedTemplate(
      await getJson(context, `/events/defaults/?organization=${data.org_pk}`),
    );

    await page.reload();
    await expect(settings).toBeVisible();
    await openTab(page, 'org-settings', 'defaults-rosters');
    await expectTemplateShown(settings, '14');
    await page.keyboard.press('Escape');
    await expect(settings).not.toBeVisible();

    await page.getByTestId('create-event-btn').click();
    const create = page.getByTestId('create-event-modal');
    await create.getByTestId('event-name-input').fill('Roster Night');
    const tomorrow = new Date(Date.now() + 86_400_000);
    await create
      .getByTestId('event-scheduled-input')
      .fill(tomorrow.toISOString().slice(0, 16));
    await openTab(page, 'event-modal', 'tournament');
    await create.getByTestId('event-tournament-name-input').fill('Roster Cup');
    await openTab(page, 'event-modal', 'rosters');
    await expectTemplateShown(create, '14');
    await create.getByTestId('form-dialog-submit').click();
    await expect(create).not.toBeVisible({ timeout: 10000 });

    const events = await getJson(
      context,
      `/events/?organization=${data.org_pk}`,
    );
    const list = (events.results ?? events) as { id: number; name: string }[];
    const created = list.find((e) => e.name === 'Roster Night');
    expect(created).toBeDefined();
    const event = await getJson(context, `/events/${created!.id}/`);
    expectSavedTemplate(event);
    expect(
      event.rosters.map((r: { name: string; capacity: number }) => [
        r.name,
        r.capacity,
      ]),
    ).toEqual([
      ['High', 8],
      ['Low', 6],
    ]);
  });

  test('a series template saves and a one-off series event starts from it', async ({
    context,
    page,
  }) => {
    await visitAndWaitForHydration(page, `/event-series/${data.series_pk}`);
    await page.getByTestId('edit-series-btn').click();
    const edit = page.getByTestId('edit-series-modal');
    await openTab(page, 'edit-series', 'rosters');
    await expect(edit.getByTestId('roster-mode-single')).toHaveAttribute(
      'data-state',
      'checked',
    );
    await fillTemplate(edit);
    await expect(edit.getByTestId('roster-sync-warning')).toBeVisible();
    await edit.getByTestId('form-dialog-submit').click();
    await expect(edit).not.toBeVisible({ timeout: 10000 });
    expectSavedTemplate(
      await getJson(context, `/events/repeaters/${data.series_pk}/`),
    );

    await page.getByTestId('create-one-off-btn').click();
    const oneOff = page.getByTestId('create-one-off-modal');
    await openTab(page, 'one-off', 'rosters');
    await expectTemplateShown(oneOff, '14');
  });

  test('an event template saves, rebuilds its rosters and blocks seats over capacity', async ({
    context,
    page,
  }) => {
    await visitAndWaitForHydration(page, `/events/${data.event_pk}`);
    await page.getByTestId('event-edit-btn').click();
    const edit = page.getByTestId('edit-event-modal');
    await openTab(page, 'edit-event', 'rosters');
    await expect(edit.getByTestId('roster-max-players-input')).toHaveValue(
      '10',
    );
    await fillTemplate(edit);

    await edit.getByTestId('roster-1-seat-add').click();
    await edit.getByTestId('roster-1-seat-0-count').fill('7');
    await edit.getByTestId('form-dialog-submit').click();
    await expect(
      edit.getByText('Special seats (7) exceed capacity (6).'),
    ).toBeVisible();
    await expect(page.getByTestId('edit-event-tab-rosters')).toHaveAttribute(
      'data-invalid',
    );
    await edit.getByTestId('roster-1-seat-0-remove').click();

    await edit.getByTestId('form-dialog-submit').click();
    await expect(edit).not.toBeVisible({ timeout: 10000 });
    const event = await getJson(context, `/events/${data.event_pk}/`);
    expectSavedTemplate(event);
    expect(event.rosters.map((r: { name: string }) => r.name)).toEqual([
      'High',
      'Low',
    ]);
    expect(event.rosters[0].seats).toHaveLength(2);
  });
});
