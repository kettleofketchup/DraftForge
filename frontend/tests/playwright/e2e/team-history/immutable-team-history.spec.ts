/**
 * Immutable team history: past draft checkpoints keep every team as it was.
 *
 * Fixture `immutable-team-history` (draft part, fixtures/team-history.ts):
 * picks 1-2 predate capture, picks 3-4 were captured, then teams were
 * renamed, re-led, substituted, dropped, re-rated and a member was deleted.
 * Each captured pick also froze the pool of players still available.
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

function pickLogRow(page: Page, pickNumber: number): Locator {
  return page
    .getByTestId('recorded-pick-log')
    .getByTestId(`recorded-pick-log-row-${pickNumber}`);
}

async function openPinned(page: Page, checkpointId: string): Promise<void> {
  await page.goto(
    `/tournament/${data.tournament_pk}/teams/draft?history_run=${data.run_id}&checkpoint=${checkpointId}`,
  );
  await expect(page.getByTestId('draft-history-navigation')).toBeVisible({
    timeout: 15_000,
  });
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
    await alpha.getByTestId('team-popover-trigger').click();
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
    const unavailable = page.getByTestId('history-unavailable');
    await expect(unavailable).toHaveCount(1);
    await expect(unavailable).toContainText('Pick 2');
    await expect(unavailable).toContainText('predates team-state capture');
    await expect(unavailable).not.toContainText('View current teams');
    await expect(page.getByTestId('pinned-draft-teams')).toHaveCount(0);
    await expect(page.getByTestId('draft-round-top')).toHaveCount(0);
    await expect(page.getByTestId('draft-header-history')).toContainText(
      'History · Pick 2 not recorded',
    );

    await unavailable.getByTestId('draft-history-first-recorded').click();
    await expect(current).toContainText('Pick 3');
    await expect(page.getByTestId('history-unavailable')).toHaveCount(0);
    await expect(page.getByTestId('recorded-pool')).toBeVisible();
  });

  test('a recorded pick shows its frozen pool, pick log and history header', async ({
    context,
    page,
  }) => {
    await asUser(context, data.viewer_pk);
    await openPinned(page, data.checkpoints.pick_4);
    const dialog = page.getByRole('dialog');

    const header = page.getByTestId('draft-header-history');
    await expect(header).toHaveText('Recorded pick 4 of 16');
    await expect(
      dialog.getByRole('button', { name: 'Live', exact: true }),
    ).toHaveCount(0);

    const summary = page.getByTestId('recorded-pick-summary');
    await expect(summary).toContainText('Pick 4');
    await expect(summary).toContainText(data.long_names.captain);
    await expect(summary).toContainText(data.long_names.team);

    const pool = page.getByTestId('recorded-pool');
    await expect(pool).toContainText(
      'Available players before pick 4 (recorded)',
    );
    const rated = pool.getByTestId(`recorded-pool-row-${data.pool_rated_pk}`);
    await expect(rated).toContainText(formatMmr(data.pool_original_mmr));
    await expect(rated).not.toContainText(formatMmr(data.pool_current_mmr));
    await expect(rated).not.toContainText('Picked');
    await expect(
      pool.getByTestId(`recorded-pool-row-${data.dropped_out_pk}`),
    ).toContainText('Picked');
    await expect(pool.getByText('Picked', { exact: true })).toHaveCount(1);

    const log = page.getByTestId('recorded-pick-log');
    await expect(log).toContainText('Picks so far');
    await expect(
      log.locator('[data-testid^="recorded-pick-log-row-"]'),
    ).toHaveCount(4);
    for (const [pick, name] of [
      [1, 'TH Player 1'],
      [2, 'TH Player 2'],
    ] as const) {
      const row = pickLogRow(page, pick);
      await expect(row).toContainText(name);
      await expect(row).toContainText('No snapshot');
      await expect(row.getByRole('button', { name: /view/i })).toHaveCount(0);
    }
    await expect(pickLogRow(page, 3)).toContainText('TH Player 3');
    await expect(pickLogRow(page, 4)).toHaveAttribute('aria-current', 'true');
    const longCaptain = pickLogRow(page, 4).getByText(data.long_names.captain, {
      exact: true,
    });
    await expect(longCaptain).toBeVisible();
    await expect(longCaptain).not.toHaveClass(/truncate/);

    await pickLogRow(page, 3)
      .getByRole('button', { name: 'View pick 3' })
      .click();
    await expect(page.getByTestId('draft-history-current')).toContainText(
      'Pick 3',
    );
    await expect(page).toHaveURL(new RegExp(data.checkpoints.pick_3));
    await expect(header).toHaveText('Recorded pick 3 of 16');
    await expect(pickLogRow(page, 3)).toHaveAttribute('aria-current', 'true');
    await expect(pickLogRow(page, 4)).toHaveCount(0);
    await expect(
      page
        .getByTestId('recorded-pool')
        .getByTestId(`recorded-pool-row-${data.dropped_out_pk}`),
    ).not.toContainText('Picked');

    await page.getByTestId('draft-history-return-live').click();
    await expect(page.getByTestId('draft-header-history')).toHaveCount(0);
    await expect(
      dialog.getByRole('button', { name: 'Live', exact: true }),
    ).toBeVisible();
  });

  test('recorded history wraps long names inside its tables at 375px', async ({
    context,
    page,
  }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await asUser(context, data.viewer_pk);
    await openPinned(page, data.checkpoints.pick_4);
    await expect(page.getByTestId('recorded-pool')).toBeVisible();

    const table = page.getByTestId('recorded-pick-log-table');
    await table.scrollIntoViewIfNeeded();
    const longTeam = pickLogRow(page, 4).getByText(data.long_names.team, {
      exact: true,
    });
    await expect(longTeam).toBeVisible();
    const tableBox = await table.boundingBox();
    const nameBox = await longTeam.boundingBox();
    expect(tableBox).not.toBeNull();
    expect(nameBox).not.toBeNull();
    if (tableBox && nameBox) {
      expect(nameBox.x).toBeGreaterThanOrEqual(tableBox.x);
      expect(nameBox.x + nameBox.width).toBeLessThanOrEqual(
        tableBox.x + tableBox.width + 1,
      );
      expect(tableBox.x + tableBox.width).toBeLessThanOrEqual(375 + 1);
    }

    const overflow = await page.evaluate(() => {
      const ids = ['recorded-pool-table', 'recorded-pick-log-table'];
      const tables = ids.map((id) => {
        const frame = document.querySelector<HTMLElement>(
          `[data-testid="${id}"]`,
        )?.parentElement;
        return frame ? frame.scrollWidth - frame.clientWidth : -1;
      });
      return {
        page: document.documentElement.scrollWidth - window.innerWidth,
        tables,
      };
    });
    expect(overflow.page).toBeLessThanOrEqual(0);
    for (const extra of overflow.tables) {
      expect(extra).toBeGreaterThanOrEqual(0);
      expect(extra).toBeLessThanOrEqual(1);
    }

    const layout = await page.evaluate(() => {
      const ids = ['recorded-pool-table', 'recorded-pick-log-table'];
      const overflowingHeaders = ids.flatMap((id) =>
        Array.from(
          document.querySelectorAll<HTMLElement>(`[data-testid="${id}"] th`),
        )
          .filter((th) => th.scrollWidth > th.clientWidth + 1)
          .map((th) => th.textContent ?? ''),
      );
      const splitWords: string[] = [];
      const cells = document.querySelectorAll<HTMLElement>(
        '[data-testid="recorded-pick-log-table"] td',
      );
      for (const cell of Array.from(cells)) {
        const walker = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
          const text = node.textContent ?? '';
          for (const match of text.matchAll(/\S+/g)) {
            const range = document.createRange();
            range.setStart(node, match.index);
            range.setEnd(node, match.index + match[0].length);
            const lines = new Set(
              Array.from(range.getClientRects()).map((r) => Math.round(r.top)),
            );
            if (lines.size > 1) splitWords.push(match[0]);
          }
        }
      }
      return { overflowingHeaders, splitWords };
    });
    expect(layout.overflowingHeaders).toEqual([]);
    expect(layout.splitWords).toEqual([]);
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
