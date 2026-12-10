import type { BrowserContext, Locator, Page, TestInfo } from '@playwright/test';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import { patchWithCsrf } from '../../fixtures/events';
import {
  expect,
  test,
  type ConfigurationScenario,
} from '../../fixtures/herodraft-configuration';
import { visitAndWaitForHydration } from '../../helpers/utils';

/**
 * Hero-draft preset picker on org defaults, event create/edit, series edit
 * and tournament settings, in a dedicated org from `deadlock_preset_controls`.
 */

const DEADLOCK_16 = {
  schema_version: 1,
  preset_key: 'deadlock-16',
  preset_version: '1',
};
const DEADLOCK_18 = { ...DEADLOCK_16, preset_key: 'deadlock-18' };
const LABEL_16 = /16 actions/;
const LABEL_18 = /18 actions/;
const REQUIRED_DETAIL =
  'Choose a Deadlock hero-draft preset before enabling auto-create.';
const TEAM_SIZE_DETAIL = 'Team size must match the hero-draft preset.';

function presetItem(scope: Locator): Locator {
  return scope.locator('[data-field="hero_draft_config"]');
}

async function choosePreset(
  page: Page,
  scope: Locator,
  label: RegExp,
): Promise<void> {
  const select = scope.getByTestId('hero-draft-preset-select');
  await select.click();
  await page.getByRole('option', { name: label }).click();
  await expect(select).toContainText(label);
}

async function openTab(page: Page, testId: string): Promise<void> {
  const tab = page.getByTestId(testId);
  await tab.click();
  await expect(tab).toHaveAttribute('data-state', 'active');
}

async function getJson<T>(context: BrowserContext, path: string): Promise<T> {
  const response = await context.request.get(`${API_URL}${path}`);
  expect(response.ok(), await response.text()).toBe(true);
  return response.json();
}

async function shot(field: Locator, testInfo: TestInfo, name: string) {
  await field.screenshot({ path: testInfo.outputPath(name) });
}

function selectionOf(body: { hero_draft_config: unknown }) {
  return body.hero_draft_config;
}

test.describe('Deadlock hero-draft preset controls (@cicd)', () => {
  let scenario: ConfigurationScenario;

  test.beforeEach(async ({ context, page, configurationScenario }) => {
    scenario = await configurationScenario('deadlock_preset_controls');
    expect(scenario.org_admin_id).not.toBeNull();
    await loginAsUser(context, scenario.org_admin_id!);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test('org defaults, new events and the series carry the preset', async ({
    context,
    page,
  }, testInfo) => {
    await visitAndWaitForHydration(page, `/organizations/${scenario.org_id}`);
    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('org-settings-button').click();
    const settings = page.getByTestId('org-settings-modal');
    await expect(settings).toBeVisible();
    await openTab(page, 'org-settings-tab-defaults-tournament');
    const defaultsField = presetItem(settings);
    await expect(
      defaultsField.getByTestId('hero-draft-preset-select'),
    ).toContainText(LABEL_16);
    await expect(
      defaultsField.getByTestId('hero-draft-preset-status'),
    ).toHaveText('Current');
    await expect(
      defaultsField.getByTestId('hero-draft-preset-details'),
    ).toBeVisible();
    await shot(defaultsField, testInfo, 'picker-deadlock-current-details.png');

    const defaultsPath = `/events/defaults/?organization=${scenario.org_id}`;
    for (const [label, selection] of [
      [LABEL_18, DEADLOCK_18],
      [LABEL_16, DEADLOCK_16],
    ] as const) {
      await choosePreset(page, defaultsField, label);
      await page.getByTestId('org-settings-save').click();
      await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0, {
        timeout: 10_000,
      });
      const saved = await getJson<{ hero_draft_config: unknown }>(
        context,
        defaultsPath,
      );
      expect(selectionOf(saved)).toEqual(selection);
    }
    await page.keyboard.press('Escape');
    await expect(settings).not.toBeVisible();

    await page.getByTestId('create-event-btn').click();
    const create = page.getByTestId('create-event-modal');
    await expect(page.getByTestId('event-name-input')).toBeVisible();
    await openTab(page, 'event-modal-tab-tournament');
    await expect(page.getByTestId('event-game-select')).toContainText(
      'Deadlock',
    );
    await expect(
      presetItem(create).getByTestId('hero-draft-preset-select'),
    ).toContainText(LABEL_16);

    await page.getByTestId('event-game-select').click();
    await page.getByTestId('event-game-select-option-1').click();
    await expect(
      presetItem(create).getByTestId('hero-draft-preset-select'),
    ).toContainText(/^Default — /);
    await shot(presetItem(create), testInfo, 'picker-dota-default.png');
    await page.getByTestId('event-game-select').click();
    await page.getByTestId('event-game-select-option-2').click();
    await expect(
      presetItem(create).getByTestId('hero-draft-preset-select'),
    ).toContainText(LABEL_16);
    await page.getByTestId('modal-cancel-button').click();
    await expect(create).not.toBeVisible();

    // A fresh, untouched form omits the key so the server inherits the default.
    await page.getByTestId('create-event-btn').click();
    await openTab(page, 'event-modal-tab-tournament');
    await expect(
      presetItem(create).getByTestId('hero-draft-preset-select'),
    ).toContainText(LABEL_16);
    await page
      .getByTestId('event-tournament-name-input')
      .fill(`Preset inheritance ${Date.now()}`);
    await openTab(page, 'event-modal-tab-event');
    const name = `Preset inheritance ${Date.now()}`;
    await page.getByTestId('event-name-input').fill(name);
    const tomorrow = new Date(Date.now() + 86_400_000);
    await page
      .getByTestId('event-scheduled-input')
      .fill(tomorrow.toISOString().slice(0, 16));
    const [request] = await Promise.all([
      page.waitForRequest(
        (r) =>
          r.method() === 'POST' && new URL(r.url()).pathname === '/api/events/',
      ),
      page.getByTestId('form-dialog-submit').click(),
    ]);
    await expect(create).not.toBeVisible({ timeout: 10_000 });
    expect(request.postDataJSON()).not.toHaveProperty('hero_draft_config');
    const response = await request.response();
    expect(response?.status()).toBe(201);
    const created = (await response!.json()) as {
      id: number;
      hero_draft_config: unknown;
      game_type: number;
    };
    expect(created.game_type).toBe(2);
    expect(selectionOf(created)).toEqual(DEADLOCK_16);

    await visitAndWaitForHydration(
      page,
      `/event-series/${scenario.repeater_id}`,
    );
    await page.getByTestId('edit-series-btn').click();
    const series = page.getByTestId('edit-series-modal');
    await expect(series).toBeVisible();
    await openTab(page, 'edit-series-tab-tournament');
    await expect(
      presetItem(series).getByTestId('hero-draft-preset-select'),
    ).toContainText(LABEL_16);
    await expect(
      presetItem(series).getByTestId('hero-draft-preset-status'),
    ).toHaveText('Current');
  });

  test('tournament settings change the preset the bracket draft uses', async ({
    context,
    page,
  }, testInfo) => {
    const tournamentPath = `/tournaments/${scenario.tournament_id}/`;
    type Tournament = {
      auto_create_hero_drafts: boolean;
      draft_options: { hero_draft_config: unknown };
    };

    const openSettings = async () => {
      await visitAndWaitForHydration(
        page,
        `/tournament/${scenario.tournament_id}`,
      );
      await page.getByTestId('tournament-edit-btn').click();
      await openTab(page, 'tournament-form-tab-config');
      return presetItem(page.getByTestId('tournament-form'));
    };

    let field = await openSettings();
    await expect(field.getByTestId('hero-draft-preset-select')).toContainText(
      LABEL_16,
    );
    await expect(field.getByTestId('hero-draft-preset-status')).toHaveText(
      'Current',
    );
    await page.keyboard.press('Escape');

    const cleared = await patchWithCsrf(
      context,
      `${API_URL}${tournamentPath}`,
      {
        draft_options: { hero_draft_config: null },
      },
    );
    expect(cleared.ok(), await cleared.text()).toBe(true);

    field = await openSettings();
    await expect(field.getByTestId('hero-draft-preset-select')).toContainText(
      'Choose a preset',
    );
    await page.getByTestId('config-auto-create-herodrafts').click();
    await expect(field.getByTestId('hero-draft-preset-required')).toBeVisible();
    await page.getByTestId('tournament-submit-button').click();
    await expect(field.getByTestId('form-error-message')).toHaveText(
      REQUIRED_DETAIL,
    );
    await shot(field, testInfo, 'picker-required-error.png');
    const rejected = await getJson<Tournament>(context, tournamentPath);
    expect(rejected.auto_create_hero_drafts).toBe(false);
    expect(rejected.draft_options.hero_draft_config).toBeNull();

    await page.getByTestId('config-auto-create-herodrafts').click();
    await choosePreset(page, field, LABEL_18);
    await page.getByTestId('tournament-submit-button').click();
    await expect(page.getByTestId('tournament-form')).not.toBeVisible({
      timeout: 10_000,
    });
    const saved = await getJson<Tournament>(context, tournamentPath);
    expect(saved.draft_options.hero_draft_config).toEqual(DEADLOCK_18);
    expect(saved.auto_create_hero_drafts).toBe(false);

    await visitAndWaitForHydration(
      page,
      `/tournament/${scenario.tournament_id}/bracket/match/${scenario.game_id}`,
    );
    const [draftResponse] = await Promise.all([
      page.waitForResponse(
        (r) =>
          r.request().method() === 'POST' &&
          r.url().includes(`/games/${scenario.game_id}/create-herodraft/`),
      ),
      page.getByTestId('view-draft-btn').click(),
    ]);
    expect(draftResponse.status()).toBe(201);
    const draft = (await draftResponse.json()) as {
      draft_config: {
        game_type: number;
        team_size: number;
        sequence_source: { key: string };
      };
    };
    expect(draft.draft_config.game_type).toBe(2);
    expect(draft.draft_config.team_size).toBe(6);
    expect(draft.draft_config.sequence_source.key).toBe('deadlock-18');
  });

  test('a 5-player event gets the team-size hint and field error', async ({
    context,
    page,
  }, testInfo) => {
    const eventId = scenario.five_player_event_id!;
    await visitAndWaitForHydration(page, `/events/${eventId}`);
    await page.getByTestId('event-edit-btn').click();
    const modal = page.getByTestId('edit-event-modal');
    await expect(modal).toBeVisible();
    await openTab(page, 'edit-event-tab-tournament');
    const field = presetItem(modal);
    await choosePreset(page, field, LABEL_16);
    await expect(field.getByTestId('hero-draft-preset-team-size')).toHaveText(
      'This preset needs 6 players per team',
    );
    await shot(field, testInfo, 'picker-team-size-hint.png');

    await modal.getByTestId('form-dialog-submit').click();
    await expect(field.getByTestId('form-error-message')).toHaveText(
      TEAM_SIZE_DETAIL,
    );
    await expect(modal).toBeVisible();
    const stored = await getJson<{ hero_draft_config: unknown }>(
      context,
      `/events/${eventId}/`,
    );
    expect(stored.hero_draft_config).toBeNull();
  });
});
