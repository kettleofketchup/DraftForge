/**
 * Immutable team history: past draft checkpoints keep every team as it was.
 *
 * Fixture `immutable-team-history` (draft part, fixtures/team-history.ts):
 * picks 1-2 predate capture, picks 3-4 were captured, then teams were
 * renamed, re-led, substituted, dropped, re-rated and a member was deleted.
 * The restart tournament holds a draft with two runs; this spec undoes and
 * re-picks its first pick through the real endpoints.
 */

import type { BrowserContext, Locator, Page } from '@playwright/test';
import { expect, loginAsUser, openDraftModal, test } from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { postWithCsrf } from '../../fixtures/events';
import {
  resetTeamHistory,
  type TeamHistoryData,
} from '../../fixtures/team-history';

let data: TeamHistoryData;

const formatMmr = (mmr: number): string => mmr.toLocaleString('en-US');

function pinnedTeam(page: Page, teamId: number): Locator {
  return page
    .getByTestId('pinned-draft-teams')
    .getByTestId(`pinned-team-${teamId}`);
}

function member(scope: Locator, pk: number): Locator {
  return scope.locator(
    `[data-testid="pinned-table-row-${pk}"], [data-testid="team-member-${pk}"]`,
  );
}

async function browseLatest(page: Page): Promise<void> {
  await page.getByTestId('browse-draft-history').click();
  await expect(page.getByTestId('draft-history-navigation')).toBeVisible();
}

async function asUser(
  context: BrowserContext,
  pk: number,
): Promise<BrowserContext> {
  await loginAsUser(context, pk);
  return context;
}

test.describe('Immutable team history: draft checkpoints (@cicd)', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetTeamHistory(context, 'draft');
    await context.close();
  });

  test('a past checkpoint keeps every team as recorded after later changes', async ({
    context,
    page,
  }) => {
    await asUser(context, data.viewer_pk);
    await openDraftModal(page, data.tournament_pk);
    await browseLatest(page);
    await expect(page.getByTestId('draft-history-current')).toContainText(
      'Pick 4',
    );

    for (const teamId of Object.values(data.teams)) {
      await expect(pinnedTeam(page, teamId)).toBeVisible();
    }

    const alpha = pinnedTeam(page, data.teams.alpha);
    await expect(alpha).toContainText(data.original_names.alpha);
    await expect(alpha).not.toContainText(data.renamed_alpha);

    const bravo = pinnedTeam(page, data.teams.bravo);
    await expect(member(bravo, data.rated_pk)).toContainText(
      formatMmr(data.original_mmr),
    );
    await expect(member(bravo, data.rated_pk)).not.toContainText(
      formatMmr(data.current_mmr),
    );
    await expect(member(bravo, data.departed_pk)).toContainText(
      `Player #${data.departed_pk}`,
    );

    const charlie = pinnedTeam(page, data.teams.charlie);
    await expect(member(charlie, data.substituted_out_pk)).toBeVisible();
    await expect(member(charlie, data.substitute_pk)).toHaveCount(0);
    await expect(
      member(pinnedTeam(page, data.teams.delta), data.dropped_out_pk),
    ).toBeVisible();

    // Opening the recorded team shows the original leadership, read-only.
    await alpha.getByRole('button', { name: /recorded roster/ }).click();
    const detail = page.getByTestId('team-pinned-detail');
    await expect(detail).toBeVisible();
    await expect(detail.getByTestId('pinned-captain')).toBeVisible();
    await expect(detail.getByTestId('pinned-deputy')).toBeVisible();
    await expect(
      detail.getByTestId(`pinned-row-${data.original_alpha.captain_pk}`),
    ).toContainText('(C)');
    await expect(
      detail.getByTestId(`pinned-row-${data.original_alpha.deputy_pk}`),
    ).not.toContainText('(C)');
    await expect(detail.getByTestId('team-manage-button')).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(detail).toBeHidden();

    await page.getByTestId('draft-history-prev').click();
    await expect(page.getByTestId('draft-history-current')).toContainText(
      'Pick 3',
    );
    await expect(
      member(pinnedTeam(page, data.teams.delta), data.dropped_out_pk),
    ).toHaveCount(0);

    await page.getByTestId('draft-history-return-live').click();
    await expect(page.getByTestId('draft-history-navigation')).toBeHidden();
    await expect(page.getByTestId('browse-draft-history')).toBeVisible();
  });

  test('the live team shows the later name while history keeps the old one', async ({
    context,
  }) => {
    await asUser(context, data.viewer_pk);
    const live = await context.request.get(
      `${API_URL}/tournaments/${data.tournament_pk}/`,
    );
    expect(live.ok()).toBeTruthy();
    const body = (await live.json()) as {
      teams: { pk: number; name: string; captain: number | null }[];
    };
    const alpha = body.teams.find((t) => t.pk === data.teams.alpha);
    expect(alpha?.name).toBe(data.renamed_alpha);
    expect(alpha?.captain).toBe(data.current_alpha.captain_pk);

    const pinned = await context.request.get(
      `${API_URL}/draft/${data.draft_pk}/checkpoints/${data.checkpoints.pick_4}/`,
    );
    expect(pinned.ok()).toBeTruthy();
    const checkpoint = (await pinned.json()) as {
      checkpoint: { team_states: Record<string, string | null> };
      states: Record<string, { payload: { name: string; captain_id: number } }>;
    };
    const stateId = checkpoint.checkpoint.team_states[String(data.teams.alpha)];
    expect(stateId).toBeTruthy();
    const state = checkpoint.states[stateId as string].payload;
    expect(state.name).toBe(data.original_names.alpha);
    expect(state.captain_id).toBe(data.original_alpha.captain_pk);
  });

  test('a deep link reloads the same checkpoint; older picks are unavailable', async ({
    context,
    page,
  }) => {
    await asUser(context, data.viewer_pk);
    await page.goto(
      `/tournament/${data.tournament_pk}/teams/draft?history_run=${data.run_id}&checkpoint=${data.checkpoints.pick_3}`,
    );
    await expect(page.getByTestId('draft-history-navigation')).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByTestId('draft-history-current')).toContainText(
      'Pick 3',
    );
    await expect(page).toHaveURL(new RegExp(data.checkpoints.pick_3));
    await page.reload();
    await expect(page.getByTestId('draft-history-current')).toContainText(
      'Pick 3',
      { timeout: 15_000 },
    );
    await expect(page).toHaveURL(new RegExp(data.checkpoints.pick_3));

    await expect(page.getByTestId('draft-history-prev')).toBeDisabled();

    // From live, the draft footer steps back past the first captured pick.
    await page.getByTestId('draft-history-return-live').click();
    const prevRound = page.locator('[data-testid="prevRoundButton"]:visible');
    const current = page.getByTestId('draft-history-current');
    await prevRound.click();
    await expect(current).toContainText('Pick 4');
    await prevRound.click();
    await expect(current).toContainText('Pick 3');
    await prevRound.click();
    const unavailable = page.getByTestId('history-unavailable').first();
    await expect(unavailable).toBeVisible();
    await expect(unavailable).toContainText('Pick 2');
    await expect(unavailable).toContainText('predates team-state capture');
    await expect(page.getByTestId('pinned-draft-teams')).toHaveCount(0);
  });

  test('a checkpoint still loading for one tournament never pins another', async ({
    context,
    page,
  }) => {
    await asUser(context, data.viewer_pk);
    await openDraftModal(page, data.tournament_pk);

    let release: () => void = () => undefined;
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route(
      `**/api/draft/${data.draft_pk}/checkpoints/**`,
      async (route) => {
        await held;
        await route.continue();
      },
    );
    await page.route(
      `**/api/draft/${data.draft_pk}/history/**`,
      async (route) => {
        await held;
        await route.continue();
      },
    );
    await page.locator('[data-testid="prevRoundButton"]:visible').click();

    await page.evaluate((path) => {
      window.history.pushState({}, '', path);
      window.dispatchEvent(new PopStateEvent('popstate'));
    }, `/tournament/${data.restart.tournament_pk}/teams/draft`);
    await expect(page).toHaveURL(
      new RegExp(`/tournament/${data.restart.tournament_pk}/`),
    );
    await expect(page.getByRole('dialog')).toContainText('TH Restart Captain', {
      timeout: 15_000,
    });
    release();

    await expect(page.getByTestId('browse-draft-history')).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByRole('dialog')).not.toContainText('TH Captain 4');
    await expect(page.getByTestId('draft-history-navigation')).toHaveCount(0);
    await expect(page.getByTestId('pinned-draft-teams')).toHaveCount(0);
    await expect(page.getByTestId('history-unavailable')).toHaveCount(0);
  });

  test('undo, re-pick and restart keep every attempt addressable', async ({
    browser,
    context,
    page,
  }) => {
    const restart = data.restart;
    await asUser(context, data.viewer_pk);
    const denied = await postWithCsrf(
      context,
      `${API_URL}/tournaments/undo-pick`,
      { draft_pk: restart.draft_pk },
    );
    expect(denied.status()).toBe(403);

    const staff = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      await loginAsUser(staff, data.staff_pk);
      const undo = await postWithCsrf(
        staff,
        `${API_URL}/tournaments/undo-pick`,
        {
          draft_pk: restart.draft_pk,
        },
      );
      expect(undo.status(), await undo.text()).toBe(200);
      const repick = await postWithCsrf(
        staff,
        `${API_URL}/tournaments/pick_player`,
        { draft_round_pk: restart.first_round_pk, user_pk: restart.repick_pk },
      );
      expect(repick.status(), await repick.text()).toBeLessThan(300);
    } finally {
      await staff.close();
    }

    await openDraftModal(page, restart.tournament_pk);
    await browseLatest(page);
    const current = page.getByTestId('draft-history-current');
    await expect(current).toContainText('Pick 1');
    await expect(current).toContainText('re-pick');

    const checkpoints = page.getByTestId('draft-history-checkpoint');
    await expect(checkpoints.locator('option')).toHaveCount(4);
    await expect(checkpoints).toContainText('undone');
    await expect(checkpoints).toContainText('superseded');

    const runs = page.getByTestId('draft-history-run');
    await expect(runs.locator('option')).toHaveCount(2);
    await runs.selectOption(restart.run_ids[0]);
    await expect(current).toContainText('Pick 1');
    await expect(current).not.toContainText('re-pick');
    await expect(checkpoints.locator('option')).toHaveCount(2);
  });
});
