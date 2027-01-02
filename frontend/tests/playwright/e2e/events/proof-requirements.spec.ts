/**
 * Steam ID and staff-validated proof (#505): staff validate a held member's
 * rank proof from the approval dialog and the reason clears; members never
 * see the validation actions; a refused member without proof sees Submit
 * proof instead of the signup form; a Steam-games event asks for a Friend ID;
 * the host turns proof on in the event's Eligibility settings.
 *
 * Uses the isolated "Proof Requirements Org" data (backend
 * tests.data.proof_requirements), reset once in beforeAll.
 */

import type { BrowserContext } from '@playwright/test';
import { expect, test } from '../../fixtures';
import { loginAsUser } from '../../fixtures/auth';
import { API_URL } from '../../fixtures/base-url';
import {
  boardRowAction,
  getCsrfToken,
  openRosterTab,
} from '../../fixtures/events';
import {
  resetProofRequirementsData,
  type ProofRequirementsData,
} from '../../fixtures/proof-requirements';

test.describe.configure({ mode: 'default' });

let data: ProofRequirementsData;

async function patchEvent(
  context: BrowserContext,
  eventPk: number,
  body: Record<string, unknown>,
): Promise<void> {
  const response = await context.request.patch(
    `${API_URL}/events/${eventPk}/`,
    { data: body, headers: { 'X-CSRFToken': await getCsrfToken(context) } },
  );
  expect(response.ok(), await response.text()).toBeTruthy();
}

test.describe('Steam ID and proof requirements (@cicd)', () => {
  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetProofRequirementsData(context);
    await context.close();
  });

  test('a plain member sees no approval or proof actions', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.viewer_pk);
    await page.goto(`/events/${data.proof_event_pk}`);
    await openRosterTab(page);
    await expect(
      page.getByTestId(`event-signup-row-${data.held_signup_pk}`),
    ).toBeVisible();
    await expect(
      page.getByTestId(`board-row-menu-${data.held_signup_pk}`),
    ).toHaveCount(0);
    await expect(
      page.getByTestId(`approve-signup-${data.held_signup_pk}`),
    ).toHaveCount(0);
    await expect(page.getByTestId('proof-panel')).toHaveCount(0);
    await expect(
      page.getByTestId(`signup-hold-reason-${data.held_signup_pk}`),
    ).toHaveCount(0);

    const denied = await context.request.post(
      `${API_URL}/organizations/${data.org_pk}/members/${data.held_pk}/proof/`,
      { data: { metric: 'rank_medal', valid: true } },
    );
    expect(denied.status()).toBe(403);
  });

  test('a refused member without proof sees Submit proof, not the form', async ({
    page,
    context,
  }) => {
    const proofRules = {
      require_validated_proof: true,
      discord_require_rank_screenshot: true,
    };
    await loginAsUser(context, data.host_pk);
    await patchEvent(context, data.steam_event_pk, {
      ...proofRules,
      ineligible_signup_handling: 'refuse',
    });
    try {
      await loginAsUser(context, data.held_pk);
      await page.goto(`/events/${data.steam_event_pk}`);
      await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
      await page.getByTestId('event-signup-btn').click();

      const dialog = page.getByTestId('signup-feedback-dialog');
      await expect(dialog).toHaveAttribute('data-mode', 'refused');
      await expect(page.getByTestId('event-signup-modal')).toHaveCount(0);
      const reason = dialog.getByTestId('signup-reason-proof_missing');
      await expect(reason).toContainText('rank medal proof');
      await expect(
        reason.getByTestId('signup-reason-action-proof_missing-submit_proof'),
      ).toHaveAttribute('href', '/profile');
    } finally {
      await loginAsUser(context, data.host_pk);
      await patchEvent(context, data.steam_event_pk, {
        require_validated_proof: false,
        discord_require_rank_screenshot: false,
        ineligible_signup_handling: 'pending_approval',
      });
    }
  });

  test('staff validate rank proof and the proof reason clears', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    await page.goto(`/events/${data.proof_event_pk}`);
    await openRosterTab(page);
    const hold = page.getByTestId(`signup-hold-reason-${data.held_signup_pk}`);
    await expect(hold).toContainText('Proof not validated');

    await boardRowAction(
      page,
      data.held_signup_pk,
      `approve-signup-${data.held_signup_pk}`,
    );
    const dialog = page.locator('[role="dialog"]');
    const panel = dialog.getByTestId('proof-rank_medal');
    await expect(panel).toBeVisible();
    await expect(panel.getByTestId('proof-rank_medal-status')).toHaveText(
      'Not validated',
    );
    await panel.getByTestId('proof-rank_medal-validate').click();
    await expect(panel.getByTestId('proof-rank_medal-status')).toContainText(
      'Validated',
    );
    await expect(
      panel.getByTestId('proof-rank_medal-invalidate'),
    ).toBeVisible();
    await dialog.getByTestId('mmr-modal-close').click();

    await expect(hold).toContainText('No unmet rules');
    const signups = await context.request.get(
      `${API_URL}/events/signups/?event=${data.proof_event_pk}`,
    );
    expect(signups.ok()).toBe(true);
    const body = (await signups.json()) as
      | { id: number; unmet_requirements: string[] }[]
      | { results: { id: number; unmet_requirements: string[] }[] };
    const rows = Array.isArray(body) ? body : body.results;
    const held = rows.find((row) => row.id === data.held_signup_pk);
    expect(held?.unmet_requirements).toEqual([]);
  });

  test('a Steam-games event asks a member without a Steam ID for one', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.no_steam_pk);
    await page.goto(`/events/${data.steam_event_pk}`);
    await expect(page.getByTestId('event-signup-btn')).toBeEnabled();
    await page.getByTestId('event-signup-btn').click();
    const modal = page.getByTestId('event-signup-modal');
    await expect(modal).toBeVisible();
    await expect(modal.getByTestId('signup-friend-id')).toBeVisible();
  });

  test('the host turns proof on for one event only', async ({
    page,
    context,
  }) => {
    await loginAsUser(context, data.host_pk);
    await page.goto(`/events/${data.steam_event_pk}`);
    await page.getByTestId('event-edit-btn').click();
    const modal = page.getByTestId('edit-event-modal');
    await modal.getByTestId('edit-event-tab-approval').click();
    await expect(modal.getByTestId('proof-max-age-days')).toHaveCount(0);
    await modal.getByTestId('require_validated_proof-toggle').check();
    await modal.getByTestId('proof-max-age-days').fill('14');
    await modal.getByTestId('form-dialog-submit').click();
    await expect(modal).not.toBeVisible({ timeout: 10000 });

    const saved = await context.request.get(
      `${API_URL}/events/${data.steam_event_pk}/`,
    );
    const event = await saved.json();
    expect(event.require_validated_proof).toBe(true);
    expect(event.proof_max_age_days).toBe(14);
    expect(event.require_steam_id_for_steam_games).toBe(true);

    const other = await context.request.get(
      `${API_URL}/events/${data.proof_event_pk}/`,
    );
    expect((await other.json()).proof_max_age_days).toBe(30);
  });
});
