import type { BrowserContext, Locator, Page } from '@playwright/test';

import {
  expect,
  loginDotaLobby,
  loginEventAdmin,
  loginOrgFeatures,
  openBracket,
  openMatchModal,
  requestLobby,
  resetDotaLobbyData,
  resetOrgFeatures,
  seedLobbyRow,
  simulatorStatus,
  test,
  visitAndWaitForHydration,
  waitForLobbyRow,
  type DotaLobbyTestData,
  type OrgFeaturesTestData,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  getCsrfToken,
  getEventsSeedData,
  postWithCsrf,
} from '../../fixtures/events';
import {
  formatReports,
  loadKnownFindings,
  partitionFindings,
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';

/**
 * Roll call (a keyboard-focused row and the approve, confirm and remove dialogs), the
 * promotion dashboard (a selected event and the message dialog) and the lobby screens
 * (a bracket node's state dot, the match dialog's lobby panel and the event's lobby
 * password) swept for rings, outlines and hover/focus growth a clip host cuts.
 *
 * Each screen seeds its own data: roll call runs on an event it creates and deletes, the
 * promotion and lobby screens reset their fixtures. A describe's tests run in order on one
 * worker, so a reset never lands mid-sweep.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

const OVERLAYS =
  '[data-slot=tooltip-content],[data-slot=popover-content],' +
  '[data-slot=select-content],[data-slot=hover-card-content]';
const PAGE_EXCLUDE = `[role=dialog],[role=alertdialog],${OVERLAYS}`;

async function expectNoClippedRings(
  page: Page,
  vp: Vp,
  route: string,
  root: string,
  exclude: string = PAGE_EXCLUDE,
  measured: string = 'button, a[href], input, select, textarea, [role=combobox]',
): Promise<void> {
  const host = page.locator(root);
  await expect(host).toHaveCount(1);
  expect(
    await host.locator(measured).count(),
    `${route}: the sweep root has nothing to measure`,
  ).toBeGreaterThan(0);
  const rings = await sweepRings(page, { root, exclude });
  const reports = [ringOnlyReport(SIZES[vp], rings)];
  const { fresh, matched, stale } = partitionFindings(reports, route, KNOWN);
  expect(
    stale.filter((s) => s.viewport === vp),
    'stale quarantine entries no longer fire; delete them from ' +
      'frontend/tests/playwright/layout-known-findings.json',
  ).toEqual([]);
  expect(fresh, `${route}\n${formatReports(reports, matched)}`).toEqual([]);
}

/** Marks the topmost open dialog as the sweep root. */
async function markDialog(page: Page): Promise<Locator> {
  const dialog = page
    .locator('[role=dialog]:visible, [role=alertdialog]:visible')
    .last();
  await expect(dialog).toBeVisible();
  await page.waitForLoadState('networkidle');
  await dialog.evaluate((el) => el.setAttribute('data-ring-root', ''));
  return dialog;
}

async function deleteWithCsrf(ctx: BrowserContext, url: string) {
  return ctx.request.delete(url, {
    headers: { 'X-CSRFToken': await getCsrfToken(ctx) },
  });
}

// ---------------------------------------------------------------------------
// Roll call
// ---------------------------------------------------------------------------

const ROLLCALL_EVENT = 'Rings Rollcall Event';
const ROLLCALL_PLAYERS = [5001, 5002, 5003, 5004, 5005, 5006];

interface Signup {
  id: number;
  user: number;
  status: string;
}

/** Deletes `only`, or every audit event left by a run that ended over an hour ago. */
async function deleteRollcallEvents(
  ctx: BrowserContext,
  orgPk: number,
  only?: number,
): Promise<void> {
  const resp = await ctx.request.get(
    `${API_URL}/events/?organization=${orgPk}`,
  );
  expect(resp.ok(), await resp.text()).toBe(true);
  const body = (await resp.json()) as
    | { id: number; name: string }[]
    | { results: { id: number; name: string }[] };
  const rows = Array.isArray(body) ? body : body.results;
  const stale = (name: string): boolean =>
    Date.now() - Number(name.slice(ROLLCALL_EVENT.length + 1)) > 3_600_000;
  const doomed = rows.filter((r) =>
    only == null
      ? r.name.startsWith(`${ROLLCALL_EVENT} `) && stale(r.name)
      : r.id === only,
  );
  for (const e of doomed) {
    const del = await deleteWithCsrf(
      ctx,
      `${API_URL}/events/${e.id}/?confirm=true`,
    );
    expect(del.status(), await del.text()).toBe(204);
  }
}

/** An event in roll call: two confirmed, two awaiting and two waiting for approval. */
async function seedRollcallEvent(ctx: BrowserContext): Promise<number> {
  const seed = await getEventsSeedData(ctx);
  await loginEventAdmin(ctx);
  await deleteRollcallEvents(ctx, seed.org_pk);

  const create = await postWithCsrf(
    ctx,
    `${API_URL}/events/?open_signups=true`,
    {
      organization: seed.org_pk,
      name: `${ROLLCALL_EVENT} ${Date.now()}`,
      description: 'Ring audit roll call',
      scheduled_at: new Date(Date.now() + 86_400_000).toISOString(),
      tournament_name: 'Rings Rollcall Tournament',
      tournament_league: seed.events_league_pk,
      tournament_type: 'single_elimination',
      timezone: 'America/New_York',
    },
  );
  expect(create.ok(), await create.text()).toBe(true);
  const eventPk = ((await create.json()) as { id: number }).id;

  const rsvp = await ctx.request.post(
    `${API_URL}/tests/events/${eventPk}/bulk-rsvp/`,
    { data: { user_pks: ROLLCALL_PLAYERS } },
  );
  expect(rsvp.ok(), await rsvp.text()).toBe(true);

  const list = await ctx.request.get(
    `${API_URL}/events/signups/?event=${eventPk}`,
  );
  const signups = ((await list.json()) as Signup[]).sort(
    (a, b) =>
      ROLLCALL_PLAYERS.indexOf(a.user) - ROLLCALL_PLAYERS.indexOf(b.user),
  );
  expect(signups).toHaveLength(ROLLCALL_PLAYERS.length);
  const approved = signups.slice(0, 4);
  for (const s of approved) {
    if (s.status === 'approved') continue;
    const resp = await postWithCsrf(
      ctx,
      `${API_URL}/events/signups/${s.id}/approve/`,
    );
    expect(resp.ok(), await resp.text()).toBe(true);
  }

  const start = await postWithCsrf(
    ctx,
    `${API_URL}/events/${eventPk}/start_roll_call/`,
  );
  expect(start.ok(), await start.text()).toBe(true);
  for (const s of approved.slice(0, 2)) {
    const resp = await postWithCsrf(
      ctx,
      `${API_URL}/events/signups/${s.id}/confirm/`,
    );
    expect(resp.ok(), await resp.text()).toBe(true);
  }
  return eventPk;
}

test.describe('roll call ring audit (@cicd)', () => {
  test.describe.configure({ mode: 'default' });

  let eventPk: number;
  let orgPk: number;

  test.beforeAll(async ({ browser }) => {
    test.setTimeout(90_000);
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      orgPk = (await getEventsSeedData(ctx)).org_pk;
      eventPk = await seedRollcallEvent(ctx);
    } finally {
      await ctx.close();
    }
  });

  test.afterAll(async ({ browser }) => {
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      await loginEventAdmin(ctx);
      if (eventPk) await deleteRollcallEvents(ctx, orgPk, eventPk);
    } finally {
      await ctx.close();
    }
  });

  test.beforeEach(async ({ context }) => {
    await loginEventAdmin(context);
  });

  async function openRollcall(page: Page, vp: Vp): Promise<void> {
    await page.setViewportSize(SIZES[vp]);
    await visitAndWaitForHydration(page, `/rollcall/${eventPk}`);
    await expect(page.getByTestId('rollcall-confirmed-section')).toBeVisible();
    await expect(page.getByTestId('rollcall-awaiting-section')).toBeVisible();
    await expect(
      page.getByTestId('rollcall-approve-btn').first(),
    ).toBeVisible();
    await page.waitForLoadState('networkidle');
  }

  /** Arrow keys move the row focus; it lands on a row other than the first. */
  async function focusRowByKeyboard(page: Page): Promise<void> {
    await page.keyboard.press('ArrowDown');
    await page.keyboard.press('ArrowDown');
    const focused = page.locator('[data-rollcall-row][data-focused]');
    await expect(focused).toHaveCount(1);
  }

  test('an action in an unfocused row opens its dialog on the first click', async ({
    page,
  }) => {
    test.setTimeout(60_000);
    await openRollcall(page, '1440x900');
    const unfocused = page
      .locator('[data-rollcall-row]:not([data-focused])')
      .filter({ has: page.getByTestId('rollcall-approve-btn') })
      .first();
    await unfocused
      .getByTestId('rollcall-approve-btn')
      .getByText('Approve')
      .click();
    await expect(page.locator('[role=dialog]:visible')).toHaveCount(1);
  });

  for (const vp of VIEWPORTS) {
    test(`roll call with a keyboard-focused row at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await openRollcall(page, vp);
      await focusRowByKeyboard(page);
      await prepareLayoutProbe(page);
      await expectNoClippedRings(
        page,
        vp,
        'rollcall:page',
        '[data-testid="rollcall-page"]',
      );
    });

    const dialogs = [
      { name: 'approve', opener: 'rollcall-approve-btn' },
      { name: 'confirm', opener: 'rollcall-confirm-btn' },
      { name: 'remove', opener: 'rollcall-reject-btn' },
    ] as const;
    for (const d of dialogs) {
      test(`roll call ${d.name} dialog at ${vp}`, async ({ page }) => {
        test.setTimeout(90_000);
        await openRollcall(page, vp);
        await prepareLayoutProbe(page);
        await page.getByTestId(d.opener).first().click();
        await markDialog(page);
        await expectNoClippedRings(
          page,
          vp,
          `rollcall:dialog:${d.name}`,
          '[data-ring-root]',
          '',
        );
      });
    }
  }
});

// ---------------------------------------------------------------------------
// Promotion dashboard
// ---------------------------------------------------------------------------

test.describe('promotion dashboard ring audit (@cicd)', () => {
  test.describe.configure({ mode: 'default' });

  let data: OrgFeaturesTestData;

  test.beforeAll(async ({ playwright }) => {
    const request = await playwright.request.newContext({
      ignoreHTTPSErrors: true,
    });
    try {
      data = await resetOrgFeatures(request);
    } finally {
      await request.dispose();
    }
  });

  test.beforeEach(async ({ context }) => {
    await loginOrgFeatures(context, 'admin');
  });

  async function openDashboard(page: Page, vp: Vp): Promise<void> {
    const eventPk = data.events.upcoming.pk;
    await page.setViewportSize(SIZES[vp]);
    await visitAndWaitForHydration(
      page,
      `/organizations/${data.orgs.features.pk}?tab=promotion&event=${eventPk}`,
    );
    await expect(page.getByTestId(`promo-event-${eventPk}`)).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await expect(
      page.locator('[data-testid^="promo-candidate-actions-"]:visible').first(),
    ).toBeVisible();
    await page.waitForLoadState('networkidle');
  }

  /** Below md the row actions sit in a menu. */
  async function openMessageDialog(page: Page): Promise<void> {
    const inline = page
      .locator('[data-testid^="promo-candidate-message-"]:visible')
      .first();
    if (!(await inline.count())) {
      await page
        .locator('[data-testid^="promo-candidate-actions-"]:visible')
        .first()
        .click();
    }
    await inline.click();
    await expect(page.getByTestId('promo-message-dialog')).toBeVisible();
  }

  for (const vp of VIEWPORTS) {
    test(`dashboard with a selected event at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await openDashboard(page, vp);
      await prepareLayoutProbe(page);
      await expectNoClippedRings(
        page,
        vp,
        'promotion:dashboard',
        '[data-testid="promotion-tab"]',
      );
    });

    test(`message dialog at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await openDashboard(page, vp);
      await prepareLayoutProbe(page);
      await openMessageDialog(page);
      await expect(page.getByTestId('promo-message-text')).toBeVisible();
      await markDialog(page);
      await expectNoClippedRings(
        page,
        vp,
        'promotion:dialog:message',
        '[data-ring-root]',
        '',
      );
    });
  }
});

// ---------------------------------------------------------------------------
// Lobby
// ---------------------------------------------------------------------------

test.describe('lobby ring audit (@cicd)', () => {
  test.describe.configure({ mode: 'default' });

  let data: DotaLobbyTestData;
  let gamePk: number;

  test.beforeAll(async ({ browser }) => {
    test.setTimeout(90_000);
    const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const simulated = (await simulatorStatus(ctx)).available;
      data = await resetDotaLobbyData(ctx);
      gamePk = data.series_event.tournament.games[0].pk;
      if (simulated) {
        await loginDotaLobby(ctx, 'staff');
        await requestLobby(ctx, gamePk);
        await waitForLobbyRow(ctx, gamePk);
      } else {
        expect((await seedLobbyRow(ctx, gamePk)).state).toBe('waiting');
      }
    } finally {
      await ctx.close();
    }
  });

  for (const vp of VIEWPORTS) {
    test(`bracket node with a lobby state dot at ${vp}`, async ({
      context,
      page,
    }) => {
      test.setTimeout(90_000);
      await loginDotaLobby(context, 'staff');
      await page.setViewportSize(SIZES[vp]);
      await openBracket(page, data.series_event.tournament.pk);
      const node = `[data-testid="bracket-match-node"][data-game-pk="${gamePk}"]`;
      await expect(
        page.locator(node).getByTestId('match-lobby-dot'),
      ).toBeVisible();
      await page.waitForLoadState('networkidle');
      await prepareLayoutProbe(page);
      await expectNoClippedRings(
        page,
        vp,
        'lobby:bracket-node',
        node,
        PAGE_EXCLUDE,
        '[data-testid="match-lobby-dot"]',
      );
    });

    test(`match dialog lobby panel at ${vp}`, async ({ context, page }) => {
      test.setTimeout(90_000);
      await loginDotaLobby(context, 'staff');
      await page.setViewportSize(SIZES[vp]);
      await openBracket(page, data.series_event.tournament.pk);
      const dialog = await openMatchModal(page, gamePk);
      await expect(dialog.getByTestId('lobby-state-badge')).toBeVisible();
      await expect(dialog.getByTestId('lobby-staff-controls')).toBeVisible();
      await page.waitForLoadState('networkidle');
      await prepareLayoutProbe(page);
      await expectNoClippedRings(
        page,
        vp,
        'lobby:match-panel',
        '[data-testid="lobby-panel"]',
        OVERLAYS,
      );
    });

    test(`event lobby password at ${vp}`, async ({ context, page }) => {
      test.setTimeout(90_000);
      await loginDotaLobby(context, 'registered');
      await page.setViewportSize(SIZES[vp]);
      await visitAndWaitForHydration(page, `/events/${data.series_event.pk}`);
      await expect(page.getByTestId('event-lobby-password-value')).toHaveText(
        data.fixed_password,
        { timeout: 15_000 },
      );
      await page.waitForLoadState('networkidle');
      await prepareLayoutProbe(page);
      await expectNoClippedRings(
        page,
        vp,
        'lobby:event-password',
        '[data-testid="event-lobby-password"]',
      );
    });
  }
});
