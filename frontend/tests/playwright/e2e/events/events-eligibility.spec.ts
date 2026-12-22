/**
 * Event eligibility on the web (#502): the pre-check shows a refusal the
 * signup form cannot fix before any form, names the help channel and the host,
 * staff see why a signup is held and re-check it, and the Eligibility tab sets
 * the refusal handling an org's new events start from.
 *
 * Uses the isolated "Eligibility UI Org" data (backend tests.data.eligibility_ui),
 * reset once in beforeAll; each test owns its own player and event.
 */

import type { BrowserContext, Page, Route } from '@playwright/test';
import { expect, test, visitAndWaitForHydration } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import {
  resetEligibilityUiData,
  type EligibilityScenario,
  type EligibilityUiData,
} from '../../fixtures/eligibility-ui';
import { postWithCsrf } from '../../fixtures/events';

test.describe.configure({ mode: 'default' });

const HELP_CHANNEL = {
  id: '950000000000000295',
  name: 'rank-help',
  type: 0,
  type_label: 'text',
};
const CHANNELS_URL = /\/api\/discord\/organizations\/\d+\/channels\//;

let data: EligibilityUiData;

interface SignupRow {
  id: number;
  user: number;
  status: string;
}

async function signupsFor(
  context: BrowserContext,
  scenario: EligibilityScenario,
): Promise<SignupRow[]> {
  const resp = await context.request.get(
    `${API_URL}/events/signups/?event=${scenario.event_pk}`,
  );
  expect(resp.ok()).toBe(true);
  const body = (await resp.json()) as SignupRow[] | { results: SignupRow[] };
  const rows = Array.isArray(body) ? body : body.results;
  return rows.filter((row) => row.user === scenario.user_pk);
}

async function openEvent(
  page: Page,
  context: BrowserContext,
  userPk: number,
  eventPk: number,
): Promise<void> {
  await loginAsUser(context, userPk);
  await visitAndWaitForHydration(page, `/events/${eventPk}`);
  await expect(page.getByTestId('event-signup-btn')).toBeVisible();
}

async function openTab(page: Page, prefix: string, tab: string) {
  const trigger = page.getByTestId(`${prefix}-tab-${tab}`);
  await trigger.click();
  await expect(trigger).toHaveAttribute('data-state', 'active');
}

test.describe('Event eligibility (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetEligibilityUiData(context);
    await context.close();
  });

  test('a refusal the form cannot fix shows the help channel and host first', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.refused;
    await openEvent(page, context, scenario.user_pk, scenario.event_pk);
    await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
    await page.getByTestId('event-signup-btn').click();

    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'refused');
    await expect(page.getByTestId('event-signup-modal')).toHaveCount(0);

    const reason = dialog.getByTestId('signup-reason-profile_incomplete');
    await expect(reason).toBeVisible();
    await expect(
      reason.getByTestId('signup-reason-channel-profile_incomplete'),
    ).toHaveText(data.channel_label);
    await expect(
      reason.getByTestId('signup-reason-action-profile_incomplete-open_ticket'),
    ).toHaveAttribute(
      'href',
      `https://discord.com/channels/${data.guild_id}/${data.channel_id}`,
    );
    const askHost = reason.getByTestId(
      'signup-reason-action-profile_incomplete-contact_host',
    );
    await expect(askHost).toHaveAttribute('href', `/user/${data.host_pk}`);
    await expect(askHost).toContainText('Ask Eligibility Host');
    await expect(
      askHost.getByTestId('signup-reason-host-avatar-profile_incomplete'),
    ).toBeVisible();
    expect(await signupsFor(context, scenario)).toEqual([]);
  });

  test('a missing Friend ID alone still opens the signup form', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.friend_id;
    await openEvent(page, context, scenario.user_pk, scenario.event_pk);
    await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
    await page.getByTestId('event-signup-btn').click();

    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    await expect(modal.getByTestId('signup-friend-id')).toBeVisible();
    await expect(page.getByTestId('signup-feedback-dialog')).toHaveCount(0);
  });

  test('staff see why a signup is held and re-check it; members do not', async ({
    page,
    context,
  }) => {
    const scenario = data.scenarios.pending;
    await openEvent(page, context, scenario.user_pk, scenario.event_pk);
    await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
    await page.getByTestId('event-signup-btn').click();
    const dialog = page.getByTestId('signup-feedback-dialog');
    await expect(dialog).toHaveAttribute('data-mode', 'pending');
    await dialog.getByTestId('signup-feedback-done').click();
    await expect(dialog).toHaveCount(0);

    const [row] = await signupsFor(context, scenario);
    expect(row.status).toBe('pending_approval');

    await page.getByTestId('event-tab-signups').click();
    await expect(
      page.getByTestId(`event-signup-status-${row.id}`),
    ).toBeVisible();
    await expect(page.getByTestId(`signup-hold-reason-${row.id}`)).toHaveCount(
      0,
    );

    await openEvent(page, context, data.host_pk, scenario.event_pk);
    await page.getByTestId('event-tab-signups').click();
    const badge = page.getByTestId(`signup-hold-reason-${row.id}`);
    await expect(badge).toContainText('At last check: Profile incomplete');
    await badge.click();
    const popover = page.getByTestId(`pending-reasons-${row.id}`);
    await expect(
      popover.getByTestId(`pending-reason-${row.id}-profile_incomplete`),
    ).toBeVisible();
    await expect(popover).toContainText('Updated');

    await popover.getByTestId(`signup-recheck-${row.id}`).click();
    await expect(
      page.getByText('Re-checked: 1 unmet rule. The status is unchanged.'),
    ).toBeVisible();
    const [after] = await signupsFor(context, scenario);
    expect(after.status).toBe('pending_approval');

    // A fixed profile refreshes the stored reasons the badge reads.
    await loginAsUser(context, scenario.user_pk);
    const fixed = await postWithCsrf(context, `${API_URL}/profile_update`, {
      nickname: 'Eligibility Pending',
    });
    expect(fixed.ok()).toBe(true);
    await openEvent(page, context, data.host_pk, scenario.event_pk);
    await page.getByTestId('event-tab-signups').click();
    await expect(
      page.getByTestId(`signup-hold-reason-${row.id}`),
    ).toContainText('No unmet rules');
  });

  test('org defaults set the refusal handling new events start from', async ({
    page,
    context,
  }) => {
    await page.route(CHANNELS_URL, (route: Route) =>
      route.fulfill({ json: { channels: [HELP_CHANNEL] } }),
    );
    await loginAsUser(context, data.host_pk);
    await visitAndWaitForHydration(page, `/organizations/${data.org_pk}`);
    await page.getByTestId('org-tab-events').click();
    await page.getByTestId('org-settings-button').click();
    await expect(page.getByTestId('org-settings-modal')).toBeVisible();

    await openTab(page, 'org-settings', 'defaults-approval');
    const refuse = page.getByTestId('ineligible-signup-handling-refuse');
    await refuse.click();
    await expect(refuse).toBeChecked();

    await openTab(page, 'org-settings', 'defaults-discord');
    await expect(
      page.getByTestId('discord-refusal-fix-label-input'),
    ).toHaveCount(0);
    await page.getByTestId('discord-refusal-fix-channel-select').click();
    await page
      .getByTestId(
        `discord-refusal-fix-channel-select-option-${HELP_CHANNEL.id}`,
      )
      .click();
    const label = page.getByTestId('discord-refusal-fix-label-input');
    await label.fill('Open a rank ticket');
    await expect(
      page.getByTestId('discord-refusal_fix_host_fallback'),
    ).toBeChecked();

    await page.getByTestId('org-settings-save').click();
    await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0, {
      timeout: 10000,
    });
    const resp = await context.request.get(
      `${API_URL}/events/defaults/?organization=${data.org_pk}`,
    );
    expect(resp.ok()).toBe(true);
    expect(await resp.json()).toMatchObject({
      ineligible_signup_handling: 'refuse',
      refusal_fix_channel_id: HELP_CHANNEL.id,
      refusal_fix_label: 'Open a rank ticket',
      refusal_fix_host_fallback: true,
    });

    await page.keyboard.press('Escape');
    await expect(page.getByTestId('org-settings-modal')).not.toBeVisible();
    await page.getByTestId('create-event-btn').click();
    await expect(page.getByTestId('event-name-input')).toBeVisible();
    await openTab(page, 'event-modal', 'approval');
    await expect(
      page.getByTestId('ineligible-signup-handling-refuse'),
    ).toBeChecked();
    await openTab(page, 'event-modal', 'discord');
    await expect(
      page.getByTestId('discord-refusal-fix-label-input'),
    ).toHaveValue('Open a rank ticket');
  });

  test('the series form sets the refusal handling and Steam ID rule on its Eligibility tab', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    await visitAndWaitForHydration(page, `/event-series/${data.series_pk}`);
    await page.getByTestId('edit-series-btn').click();
    const modal = page.getByTestId('edit-series-modal');
    await expect(modal).toBeVisible();
    await openTab(page, 'edit-series', 'approval');
    const refuse = modal.getByTestId('ineligible-signup-handling-refuse');
    await expect(
      modal.getByTestId('ineligible-signup-handling-pending_approval'),
    ).toBeChecked();
    await refuse.click();
    await expect(refuse).toBeChecked();
    const steamGames = modal.getByTestId(
      'require_steam_id_for_steam_games-toggle',
    );
    await expect(steamGames).not.toBeChecked();
    await steamGames.check();
    await modal.getByTestId('form-dialog-submit').click();
    await expect(modal).not.toBeVisible({ timeout: 10000 });

    const resp = await context.request.get(
      `${API_URL}/events/repeaters/${data.series_pk}/`,
    );
    expect(resp.ok()).toBe(true);
    expect(await resp.json()).toMatchObject({
      ineligible_signup_handling: 'refuse',
      require_steam_id_for_steam_games: true,
    });
  });
});
