import type { Browser, Page } from '@playwright/test';

import {
  captainsOf,
  expect,
  expireDraftClock,
  loginAdmin,
  loginAsUser,
  openDraftModal,
  patchWithCsrf,
  readyUp,
  resetTimerTournament,
  startDraftAsStaff,
  test,
  type TimerTournament,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  expectBoxInside,
  formatReports,
  loadKnownFindings,
  partitionFindings,
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';

/**
 * Team draft states swept for rings, outlines and hover/focus growth a clip host cuts: the
 * current pick (snake and shuffle), a draining reserve, the tie roll winner, the completed
 * view, the draft style dialog and the draft reset summary. Serial: the reserve, tie and
 * reset cases reset and mutate their tournaments, which no other layout spec touches.
 */
test.describe.configure({ mode: 'serial', retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1440x900': { width: 1440, height: 900 },
};
const VIEWPORTS: Vp[] = ['375x667', '1440x900'];

/** RING_EXCLUDE without the dialogs: the sweep's root is a dialog. */
const OVERLAYS =
  '[data-slot=tooltip-content],[data-slot=popover-content],' +
  '[data-slot=select-content],[data-slot=hover-card-content]';

const TIMER_KEY = 'draft_timer_skip';
const TIMER_GRACE_MS = 20_000;
const TIE_KEY = 'shuffle_tie_resolution';
const RESET_KEY = 'bracket_complete';

async function markTopDialog(page: Page): Promise<void> {
  const dialog = page.locator('[role=dialog]:visible').last();
  await expect(dialog).toBeVisible();
  await page.evaluate(() =>
    document
      .querySelectorAll('[data-ring-root]')
      .forEach((el) => el.removeAttribute('data-ring-root')),
  );
  await dialog.evaluate((el) => el.setAttribute('data-ring-root', ''));
}

async function expectNoClippedRings(
  page: Page,
  vp: Vp,
  name: string,
  root = '[data-ring-root]',
): Promise<void> {
  const rings = await sweepRings(page, { root, exclude: OVERLAYS });
  const reports = [ringOnlyReport(SIZES[vp], rings)];
  const { fresh, matched, stale } = partitionFindings(
    reports,
    `teamdraft:${name}`,
    KNOWN,
  );
  expect(
    stale.filter((s) => s.viewport === vp),
    'stale quarantine entries no longer fire; delete them from ' +
      'frontend/tests/playwright/layout-known-findings.json',
  ).toEqual([]);
  expect(fresh, `${name}\n${formatReports(reports, matched)}`).toEqual([]);
}

async function resetTournamentPk(page: Page, key: string): Promise<number> {
  const t = await resetTimerTournament(page.context(), key);
  return t.pk;
}

async function startTimerDraft(browser: Browser): Promise<TimerTournament> {
  const admin = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    await loginAdmin(admin);
    const t = await resetTimerTournament(admin, TIMER_KEY);
    for (const captain of captainsOf(t)) {
      const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
      try {
        await loginAsUser(ctx, captain);
        await readyUp(ctx, t.draft.pk);
      } finally {
        await ctx.close();
      }
    }
    await startDraftAsStaff(admin, t.draft.pk);
    await expireDraftClock(admin, t.draft.pk, TIMER_GRACE_MS + 2_000);
    return t;
  } finally {
    await admin.close();
  }
}

test.describe('team draft ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  test('staff mobile footer fits inside the draft dialog at 375x667', async ({
    page,
  }) => {
    test.setTimeout(90_000);
    await page.setViewportSize(SIZES['375x667']);
    await openDraftModal(
      page,
      await resetTournamentPk(page, 'draft_completed'),
    );
    const dialog = page.locator('[role=dialog]:visible').last();
    const more = dialog
      .getByRole('button', { name: 'More', exact: true })
      .and(dialog.locator(':visible'));
    await expect(more).toBeVisible();
    await expect(
      dialog.locator('button:has(svg.lucide-shield-alert):visible'),
    ).toBeVisible();
    await expect(
      dialog.locator('[data-testid="undoPickButton"]:visible'),
    ).toBeVisible();
    await expectBoxInside(more, dialog, 'More');

    const controls = [
      dialog.locator('button:has(svg.lucide-shield-alert):visible'),
      dialog.locator('[data-testid="undoPickButton"]:visible'),
      dialog.locator('[data-testid="prevRoundButton"]:visible'),
      dialog.locator('[data-testid="nextRoundButton"]:visible'),
      more,
    ];
    const boxes = await Promise.all(controls.map((c) => c.boundingBox()));
    for (const [i, box] of boxes.entries()) {
      expect(box, `footer control ${i}`).not.toBeNull();
      expect(box!.height, `footer control ${i} height`).toBeCloseTo(44, 0);
      expect(box!.width, `footer control ${i} width`).toBeCloseTo(44, 0);
      expect(box!.y, `footer control ${i} on the first row`).toBeCloseTo(
        boxes[0]!.y,
        0,
      );
    }
  });

  for (const vp of VIEWPORTS) {
    test(`snake draft with a current pick at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(
        page,
        await resetTournamentPk(page, 'draft_in_progress'),
      );
      await expect(page.getByTestId('upcoming-pick-0')).toBeVisible();
      await prepareLayoutProbe(page);
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'snake-current-pick');
    });

    test(`shuffle draft with a current pick at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(
        page,
        await resetTournamentPk(page, 'shuffle_draft_in_progress'),
      );
      await expect(page.getByTestId('pick-order-captain-0')).toBeVisible();
      await prepareLayoutProbe(page);
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'shuffle-current-pick');
    });

    test(`draft style dialog at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(
        page,
        await resetTournamentPk(page, 'draft_in_progress'),
      );
      await prepareLayoutProbe(page);
      await page
        .locator('[role=dialog] button:has(svg.lucide-shield-alert):visible')
        .first()
        .click();
      await page.getByTestId('change-draft-style-option').click();
      await expect(
        page.locator('[role=dialog]').filter({ hasText: 'Draft Style' }),
      ).toBeVisible();
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'draft-style-dialog');
    });

    test(`completed draft view at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(
        page,
        await resetTournamentPk(page, 'draft_completed'),
      );
      await expect(page.getByTestId('completed-team-draft-view')).toBeVisible();
      await prepareLayoutProbe(page);
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'completed-view');
    });

    test(`completed draft positions tab at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(
        page,
        await resetTournamentPk(page, 'draft_completed'),
      );
      await page
        .locator(
          '[data-testid="completed-team-draft-view"] [role=tab]:has-text("Guessed Positions")',
        )
        .first()
        .click();
      await prepareLayoutProbe(page);
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'completed-positions');
    });

    test(`completed draft full history at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(
        page,
        await resetTournamentPk(page, 'draft_completed'),
      );
      if (vp === '375x667') {
        await page
          .locator('[role=dialog] button:has-text("More"):visible')
          .click();
      }
      await page
        .locator('[role=dialog] button:has-text("View Full Draft"):visible')
        .click();
      await expect(page.getByTestId('completed-team-draft-view')).toHaveCount(
        0,
      );
      await prepareLayoutProbe(page);
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'completed-full-draft');
    });

    test(`draft reset summary at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      const ctx = page.context();
      const t = await resetTimerTournament(ctx, RESET_KEY);
      // A played team with no captain is kept out of the redraft.
      const cleared = await patchWithCsrf(
        ctx,
        `${API_URL}/teams/${t.teams[0].pk}/`,
        { captain_id: null },
      );
      expect(cleared.ok(), await cleared.text()).toBe(true);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(page, t.pk);
      await page
        .locator('[role=dialog] button:has(svg.lucide-shield-alert):visible')
        .first()
        .click();
      await page.getByTestId('restart-draft-option').click();
      await page.getByTestId('restart-draft-confirm').click();
      await page.getByTestId('draft-force-reset-confirm').click();
      const summary = page.getByTestId('draft-reset-summary');
      await expect(summary.getByTestId('draft-reset-team')).not.toHaveCount(0);
      await prepareLayoutProbe(page);
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'draft-reset-summary');
    });

    test(`reserve draining at ${vp}`, async ({ page, browser }) => {
      test.setTimeout(90_000);
      const t = await startTimerDraft(browser);
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(page, t.pk);
      await expect(page.getByTestId('draft-clock-bar')).toHaveAttribute(
        'data-phase',
        'reserve',
      );
      await expect(
        page.locator(
          '[data-testid^="draft-clock-reserve-"][data-draining=true]',
        ),
      ).not.toHaveCount(0);
      await prepareLayoutProbe(page);
      await markTopDialog(page);
      await expectNoClippedRings(page, vp, 'reserve-draining');
    });

    test(`tie roll winner at ${vp}`, async ({ page }) => {
      test.setTimeout(90_000);
      const pk = await resetTournamentPk(page, TIE_KEY);
      await page.clock.install();
      await page.setViewportSize(SIZES[vp]);
      await openDraftModal(page, pk);
      await prepareLayoutProbe(page);
      await page
        .locator('[role=dialog] [data-testid="pickPlayerButton"]:visible')
        .first()
        .click();
      await page
        .getByRole('alertdialog')
        .getByTestId('confirmPickButton')
        .click();
      const winner = page.locator(
        '[data-testid^="tie-roll-row-"][data-winner=true]',
      );
      await expect(winner).toBeVisible({ timeout: 15_000 });
      // Hold the popup on the winner frame while it is measured.
      await page.clock.pauseAt(await page.evaluate(() => Date.now() + 250));
      await expect(winner).toBeVisible();
      await expectNoClippedRings(
        page,
        vp,
        'tie-roll',
        '[data-testid="tie-roll-popup"]',
      );
    });
  }
});
