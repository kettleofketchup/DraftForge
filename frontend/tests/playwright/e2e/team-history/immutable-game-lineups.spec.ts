/**
 * Immutable game lineups: a locked game keeps both sides as they were.
 *
 * Fixture `immutable-team-history` (lineups part, fixtures/team-history.ts):
 * game W1-0 was locked as v1 (Alpha vs Bravo); afterwards Alpha was renamed
 * and got a new captain and a Bravo member was deleted. Game W1-1 is a
 * completed game imported as unknown before rollout. This spec records a
 * staff correction (v2) through the real endpoint and checks v1 stays as it
 * was, for viewers without permission as well as for staff.
 */

import type { BrowserContext, Locator, Page } from '@playwright/test';
import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import { postWithCsrf } from '../../fixtures/events';
import {
  resetTeamHistory,
  type TeamHistoryData,
} from '../../fixtures/team-history';

let data: TeamHistoryData;
const REASON = 'Bravo could not field a team; Charlie played this game.';

interface StateEnvelope {
  payload: { name: string; captain_id: number | null; member_ids: number[] };
}

interface Revision {
  id: string;
  version: number;
  kind: string;
  radiant_state_id: string | null;
  dire_state_id: string | null;
  radiant_team_identity_id: number;
  dire_team_identity_id: number;
  actor_id?: number | null;
  reason?: string;
}

interface HistoryPage {
  revisions: Revision[];
  states: Record<string, StateEnvelope>;
  active_revision_id: string | null;
  active_version: number | null;
  next_cursor: string | null;
}

function lineups() {
  return data.lineups;
}

function gameUrl(path: string): string {
  return `${API_URL}/game/${lineups().locked_game_pk}/lineup/${path}`;
}

async function getJson<T>(context: BrowserContext, url: string): Promise<T> {
  const resp = await context.request.get(url);
  expect(resp.status(), await resp.text()).toBe(200);
  return (await resp.json()) as T;
}

async function correct(
  context: BrowserContext,
  expectedVersion: number,
): Promise<{ status: number; body: Record<string, unknown> }> {
  const resp = await postWithCsrf(context, gameUrl('correct/'), {
    expected_version: expectedVersion,
    reason: REASON,
    dire_team_id: lineups().teams.charlie,
  });
  return { status: resp.status(), body: await resp.json() };
}

async function openMatch(page: Page, position: number): Promise<Locator> {
  await visitAndWaitForHydration(
    page,
    `/tournament/${lineups().tournament_pk}/games`,
  );
  await expect(page.getByTestId('bracketContainer')).toBeVisible({
    timeout: 15_000,
  });
  await page
    .locator(
      `[data-testid="bracket-match-node"][data-bracket-type="winners"][data-round="1"][data-position="${position}"]`,
    )
    .click();
  const modal = page.getByTestId('matchStatsModal');
  await expect(modal).toBeVisible();
  return modal;
}

async function box(locator: Locator) {
  const b = await locator.boundingBox();
  expect(b, 'element has a layout box').not.toBeNull();
  return b as NonNullable<typeof b>;
}

async function expectVersionsInsideList(modal: Locator): Promise<void> {
  const list = await box(modal.getByTestId('lineup-history').locator('ul'));
  const versions = modal.locator('button[data-testid^="lineup-version-"]');
  const count = await versions.count();
  expect(count).toBeGreaterThan(1);
  for (let i = 0; i < count; i++) {
    const version = versions.nth(i);
    await version.hover();
    await expect
      .poll(async () =>
        version.evaluate((el) => {
          const b = el.getBoundingClientRect();
          const p = el.closest('ul')!.getBoundingClientRect();
          const cs = getComputedStyle(el);
          const after = getComputedStyle(el, '::after');
          const spill = cs.overflowX === 'visible' && Number(after.opacity) > 0;
          const left = spill ? b.left + parseFloat(after.left) : b.left;
          const right = spill ? b.right - parseFloat(after.right) : b.right;
          return Math.max(p.left - left, right - p.right, 0);
        }),
      )
      .toBeLessThanOrEqual(0.5);
    const b = await box(version);
    expect(b.x).toBeGreaterThanOrEqual(list.x - 0.5);
    expect(b.x + b.width).toBeLessThanOrEqual(list.x + list.width + 0.5);
  }
}

async function expectSingleLineHeader(node: Locator): Promise<void> {
  const title = await box(node.locator('[data-slot="base-node-title"]'));
  const status = await box(node.locator('header [data-slot="badge"]').last());
  const nodeBox = await box(node);
  expect(
    Math.abs(title.y + title.height / 2 - (status.y + status.height / 2)),
  ).toBeLessThanOrEqual(2);
  expect(title.height).toBeLessThanOrEqual(20);
  const marker = await box(node.getByTestId('match-current-teams'));
  expect(marker.x).toBeGreaterThanOrEqual(nodeBox.x);
  expect(marker.x + marker.width).toBeLessThanOrEqual(
    nodeBox.x + nodeBox.width,
  );
  expect(title.x + title.width).toBeLessThanOrEqual(marker.x);
  expect(marker.x + marker.width).toBeLessThanOrEqual(status.x);
  expect(
    await node
      .getByTestId('match-current-teams')
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  ).toBe(true);
}

test.describe('Immutable team history: game lineups (@cicd)', () => {
  test.describe.configure({ mode: 'serial' });

  test.beforeAll(async ({ browser }) => {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    data = await resetTeamHistory(context, 'lineups');
    await context.close();
  });

  test('a locked game shows both recorded sides; an unknown game says so', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.viewer_pk);
    const modal = await openMatch(page, 0);
    await expect(modal.getByTestId('lineup-status')).toHaveAttribute(
      'data-lineup-status',
      'locked',
    );
    const radiant = modal.getByTestId('lineup-side-radiant');
    await expect(radiant).toHaveAttribute('data-team-view', 'pinned');
    await expect(radiant).toContainText(lineups().original_names.alpha);
    await expect(radiant).not.toContainText(lineups().renamed_alpha);
    await expect(radiant).toContainText('TH Lineup Captain 1');
    await expect(modal.getByTestId('lineup-side-dire')).toHaveAttribute(
      'data-team-view',
      'pinned',
    );
    await expect(modal.getByTestId('lineup-lock-btn')).toHaveCount(0);
    await expect(modal.getByTestId('lineup-correct-btn')).toHaveCount(0);

    await radiant.getByTestId('team-popover-trigger').click();
    const detail = page.getByTestId('team-pinned-detail');
    await expect(detail).toBeVisible();
    await expect(detail).toContainText(lineups().original_names.alpha);
    await expect(detail).not.toContainText(lineups().renamed_alpha);
    await page.keyboard.press('Escape');
    await expect(detail).toBeHidden();
    await expect(radiant).toHaveAttribute('data-team-view', 'pinned');
    await page.keyboard.press('Escape');
    await expect(modal).toBeHidden();

    const unknownNode = page.locator(
      '[data-testid="bracket-match-node"][data-bracket-type="winners"][data-round="1"][data-position="1"]',
    );
    await expectSingleLineHeader(unknownNode);
    const unknown = await openMatch(page, 1);
    await expect(unknown.getByTestId('lineup-status')).toHaveAttribute(
      'data-lineup-status',
      'unknown',
    );
    await expect(
      unknown.getByTestId('lineup-side-radiant'),
    ).not.toHaveAttribute('data-team-view', 'pinned');
  });

  test('league matches keep the locked side on desktop and phone', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.viewer_pk);
    const tournament = await getJson<{ league: { pk: number } }>(
      context,
      `${API_URL}/tournaments/${lineups().tournament_pk}/`,
    );
    await visitAndWaitForHydration(
      page,
      `/leagues/${tournament.league.pk}/matches`,
    );
    const card = page.getByTestId(
      `league-match-card-${lineups().locked_game_pk}`,
    );
    await expect(card).toBeVisible();
    const radiant = card.getByTestId('league-match-radiant');
    await expect(radiant).toContainText(lineups().original_names.alpha);
    await expect(radiant).not.toContainText(lineups().renamed_alpha);
    await expect(radiant).not.toContainText('TH Lineup Player 1');
    for (const viewport of [
      { width: 1440, height: 900 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(viewport);
      const b = await box(card);
      expect(b.x).toBeGreaterThanOrEqual(0);
      expect(b.x + b.width).toBeLessThanOrEqual(viewport.width);
      await expect(
        page
          .getByTestId(`league-match-card-${lineups().unknown_game_pk}`)
          .getByTestId('league-match-current-teams'),
      ).toBeVisible();
    }
  });

  test('the HeroDraft top bar uses the locked captain', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.staff_pk);
    const created = await postWithCsrf(
      context,
      `${API_URL}/games/${lineups().locked_game_pk}/create-herodraft/`,
      {},
    );
    expect([200, 201]).toContain(created.status());
    const draft = (await created.json()) as { id: number };
    await page.setViewportSize({ width: 1440, height: 900 });
    await visitAndWaitForHydration(page, `/herodraft/${draft.id}`);
    await expect(page.getByTestId('herodraft-topbar')).toBeVisible();
    await expect(page.getByTestId('herodraft-team-a-captain-name')).toHaveText(
      'TH Lineup Captain 1',
    );
    await expect(page.getByTestId('herodraft-team-a-member-0-name')).toHaveText(
      'TH Lineup Player 1',
    );
  });

  test('viewers and captains cannot correct a lineup', async ({ browser }) => {
    for (const pk of [data.viewer_pk, lineups().captain_pk]) {
      const context = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        await loginAsUser(context, pk);
        const { status } = await correct(context, 1);
        expect(status).toBe(403);
        const lock = await postWithCsrf(context, gameUrl('lock/'), {
          expected_version: 1,
        });
        expect(lock.status()).toBe(403);
      } finally {
        await context.close();
      }
    }
    const anonymous = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const history = await getJson<HistoryPage>(
        anonymous,
        gameUrl('history/'),
      );
      expect(history.active_version).toBe(1);
      expect(history.revisions).toHaveLength(1);
    } finally {
      await anonymous.close();
    }
  });

  test('a staff correction appends v2 and v1 still resolves as recorded', async ({
    browser,
  }) => {
    const staff = await browser.newContext({ ignoreHTTPSErrors: true });
    let v2: Revision;
    try {
      await loginAsUser(staff, data.staff_pk);
      const first = await correct(staff, 1);
      expect(first.status, JSON.stringify(first.body)).toBe(200);
      v2 = (first.body.lineup as Revision) ?? null;
      expect(v2.version).toBe(2);
      expect(v2.kind).toBe('correction');
      expect(v2.reason).toBe(REASON);

      const stale = await correct(staff, 1);
      expect(stale.status).toBe(409);
      expect(stale.body.code).toBe('stale_lineup_version');
    } finally {
      await staff.close();
    }

    const fresh = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const detail = await getJson<{
        revision: Revision;
        states: Record<string, StateEnvelope>;
        active_revision_id: string | null;
      }>(fresh, gameUrl(`revisions/${lineups().locked_revision_id}/`));
      expect(detail.revision.version).toBe(1);
      expect(detail.revision.kind).toBe('explicit_lock');
      expect(detail.active_revision_id).toBe(v2.id);
      expect(detail.revision).not.toHaveProperty('actor_id');
      expect(detail.revision).not.toHaveProperty('reason');
      const radiant =
        detail.states[detail.revision.radiant_state_id as string].payload;
      expect(radiant.name).toBe(lineups().original_names.alpha);
      expect(radiant.captain_id).toBe(lineups().original_alpha_captain_pk);
      const dire = detail.states[detail.revision.dire_state_id as string];
      expect(dire.payload.name).toBe(lineups().original_names.bravo);
      expect(dire.payload.member_ids).toContain(lineups().departed_pk);

      const firstPage = await getJson<HistoryPage>(
        fresh,
        gameUrl('history/?limit=1'),
      );
      expect(firstPage.revisions.map((r) => r.version)).toEqual([2]);
      expect(firstPage.revisions[0]).not.toHaveProperty('reason');
      expect(firstPage.next_cursor).toBeTruthy();
      const secondPage = await getJson<HistoryPage>(
        fresh,
        gameUrl(
          `history/?limit=1&cursor=${encodeURIComponent(firstPage.next_cursor as string)}`,
        ),
      );
      expect(secondPage.revisions.map((r) => r.id)).toEqual([
        lineups().locked_revision_id,
      ]);
      expect(secondPage.next_cursor).toBeNull();
    } finally {
      await fresh.close();
    }
  });

  test('staff browse versions and return to the active lineup', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.staff_pk);
    const modal = await openMatch(page, 0);
    const dire = modal.getByTestId('lineup-side-dire');
    await expect(dire).toContainText(lineups().original_names.charlie);
    await modal.getByTestId('lineup-history-toggle').click();
    const v1 = modal.getByTestId(
      `lineup-version-${lineups().locked_revision_id}`,
    );
    await expect(v1).toBeVisible();
    await expect(modal.getByTestId('lineup-history')).toContainText(REASON);
    await v1.click();
    await expect(modal.getByTestId('lineup-selected-banner')).toContainText(
      'v1',
    );
    await expect(dire).toContainText(lineups().original_names.bravo);
    await expect(page).toHaveURL(
      new RegExp(`lineup_revision=${lineups().locked_revision_id}`),
    );
    await expect(v1).toHaveAttribute('aria-current', 'true');
    await expectVersionsInsideList(modal);
    await page.setViewportSize({ width: 390, height: 844 });
    await expectVersionsInsideList(modal);
    await modal.getByTestId('lineup-return-active').click();
    await expect(modal.getByTestId('lineup-selected-banner')).toBeHidden();
    await expect(dire).toContainText(lineups().original_names.charlie);
  });

  test('setting and unsetting a result keeps the corrected lineup', async ({
    browser,
  }) => {
    const staff = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      await loginAsUser(staff, data.staff_pk);
      const before = await getJson<HistoryPage>(staff, gameUrl('history/'));
      const advance = `${API_URL}/bracket/games/${lineups().locked_game_pk}/advance-winner/`;
      const set = await postWithCsrf(staff, advance, { winner: 'radiant' });
      expect(set.status(), await set.text()).toBe(200);
      const unset = await postWithCsrf(staff, advance, { winner: null });
      expect(unset.status(), await unset.text()).toBe(200);
      const after = await getJson<HistoryPage>(staff, gameUrl('history/'));
      expect(after.active_revision_id).toBe(before.active_revision_id);
      expect(after.active_version).toBe(2);
      expect(after.revisions.map((r) => r.version)).toEqual([2, 1]);
    } finally {
      await staff.close();
    }
  });

  test('an unknown pending game keeps its header readable', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.staff_pk);
    const unset = await postWithCsrf(
      context,
      `${API_URL}/bracket/games/${lineups().unknown_game_pk}/advance-winner/`,
      { winner: null },
    );
    expect(unset.status(), await unset.text()).toBe(200);
    await visitAndWaitForHydration(
      page,
      `/tournament/${lineups().tournament_pk}/games`,
    );
    const node = page.locator(
      '[data-testid="bracket-match-node"][data-bracket-type="winners"][data-round="1"][data-position="1"]',
    );
    await expect(node).toBeVisible();
    await expectSingleLineHeader(node);
  });

  test('staff record a correction from the match details dialog', async ({
    context,
    page,
  }) => {
    const reason = 'Bravo fielded its team after all.';
    await loginAsUser(context, data.staff_pk);
    const modal = await openMatch(page, 0);
    await modal.getByTestId('lineup-correct-btn').click();
    const dialog = page.getByTestId('lineup-correction-dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByTestId('lineup-correction-dire').click();
    await page
      .getByTestId(`lineup-correction-team-${lineups().teams.bravo}`)
      .click();
    await dialog.getByTestId('lineup-correction-reason').fill(reason);
    await dialog.getByTestId('lineup-correction-confirm').check();
    await dialog.getByTestId('lineup-correction-submit').click();
    await expect(dialog).toBeHidden();

    await expect(modal.getByTestId('lineup-status')).toContainText('v3');
    const dire = modal.getByTestId('lineup-side-dire');
    await expect(dire).toHaveAttribute('data-team-view', 'pinned');
    await expect(dire).toContainText(lineups().original_names.bravo);
    await modal.getByTestId('lineup-history-toggle').click();
    await expect(modal.getByTestId('lineup-history')).toContainText(reason);
    await expect(
      modal.locator('button[data-testid^="lineup-version-"]'),
    ).toHaveCount(3);
  });
});
