/**
 * Match operations on the Swiss `regular` scenario: reports, staff confirmation,
 * reschedules, staff results and the next Swiss round.
 */

import type { BrowserContext, Page } from '@playwright/test';
import {
  expect,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  resetSeasonScenario,
  seasonRoundMatches,
  type SeasonMatchRef,
  type SeasonScenarioData,
} from '../../fixtures/seasons';

async function openSchedule(
  page: Page,
  context: BrowserContext,
  userPk: number,
  base: string,
) {
  await loginAsUser(context, userPk);
  await visitAndWaitForHydration(page, `${base}/schedule`);
  await expect(page.getByTestId('season-schedule-round-2')).toBeVisible();
}

async function confirmFromQueue(page: Page, matchPk: number) {
  await page.getByTestId(`season-reported-confirm-${matchPk}`).click();
  await expect(page.getByTestId('season-confirm-report-dialog')).toBeVisible();
  await page.getByTestId('season-confirm-report-confirm').click();
  await expect(page.getByTestId(`season-reported-row-${matchPk}`)).toHaveCount(
    0,
  );
  await expect(page.getByTestId(`season-match-status-${matchPk}`)).toHaveText(
    'Completed',
  );
}

async function enterSweep(page: Page, matchPk: number) {
  await page.getByTestId(`season-match-result-${matchPk}`).click();
  await expect(page.getByTestId('season-staff-result-dialog')).toBeVisible();
  await page.getByTestId('season-staff-result-game-1-a').click();
  await page.getByTestId('season-staff-result-game-2-a').click();
  await page.getByTestId('season-staff-result-submit').click();
  await expect(page.getByTestId(`season-match-status-${matchPk}`)).toHaveText(
    'Completed',
  );
}

test.describe('Season schedule and results (@cicd)', () => {
  let data: SeasonScenarioData;
  let base: string;
  let p1: SeasonMatchRef;
  let p2: SeasonMatchRef;
  let p3: SeasonMatchRef;

  test.beforeEach(async ({ request }) => {
    data = await resetSeasonScenario(request, 'regular');
    base = `/leagues/${data.league_pk}/seasons/${data.season_pk}`;
    [p1, p2, p3] = await seasonRoundMatches(
      request,
      data.season_pk,
      'regular',
      2,
    );
  });

  test('staff confirm the reported match and the standings update', async ({
    page,
    context,
  }) => {
    await openSchedule(page, context, data.users.staff.pk, base);
    const queue = page.getByTestId('season-reported-queue');
    await expect(
      queue.getByTestId(`season-reported-row-${p1.pk}`),
    ).toContainText(p1.team_a!.name);
    await expect(
      page.getByTestId(`season-reported-response-${p1.pk}`),
    ).toContainText('Not answered');
    await confirmFromQueue(page, p1.pk);

    await page.getByTestId('season-tab-standings').click();
    const row = page.getByTestId(new RegExp(`-row-${p1.team_a!.pk}$`));
    await expect(row).toBeVisible();
    await expect(row).toContainText('4');
  });

  test('a captain reports a played match and staff confirm it', async ({
    page,
    context,
  }) => {
    await openSchedule(page, context, data.users.captainB.pk, base);
    await page.getByTestId(`season-match-report-${p2.pk}`).click();
    await expect(page.getByTestId('season-report-dialog')).toBeVisible();
    await page.getByTestId('season-report-game-1-a').click();
    await page.getByTestId('season-report-game-2-b').click();
    await page.getByTestId('season-report-submit').click();
    await expect(page.getByTestId(`season-match-status-${p2.pk}`)).toHaveText(
      'Reported',
    );

    await openSchedule(page, context, data.users.staff.pk, base);
    await confirmFromQueue(page, p2.pk);
    await expect(page.getByTestId(`season-match-score-${p2.pk}`)).toHaveText(
      '1–1',
    );
  });

  test('the opponent captain accepts a pending reschedule', async ({
    page,
    context,
  }) => {
    await openSchedule(page, context, data.users.captainD.pk, base);
    const before = await page
      .getByTestId(`season-match-time-${p3.pk}`)
      .getAttribute('datetime');
    await expect(
      page.getByTestId(`season-match-reschedule-${p3.pk}`),
    ).toBeVisible();
    await page.getByTestId(`season-match-accept-reschedule-${p3.pk}`).click();
    await expect(
      page.getByTestId(`season-match-reschedule-${p3.pk}`),
    ).toHaveCount(0);
    await expect(
      page.getByTestId(`season-match-time-${p3.pk}`),
    ).not.toHaveAttribute('datetime', before ?? '');
  });

  test('staff finish round 2 and an admin generates round 3', async ({
    page,
    context,
  }) => {
    await openSchedule(page, context, data.users.staff.pk, base);
    await confirmFromQueue(page, p1.pk);
    await enterSweep(page, p2.pk);

    await page.getByTestId(`season-match-set-time-${p3.pk}`).click();
    await expect(page.getByTestId('season-schedule-dialog')).toBeVisible();
    await page.getByTestId('season-schedule-at').fill('2020-01-05T19:00');
    await page.getByTestId('season-schedule-submit').click();
    await expect(page.getByTestId('season-schedule-dialog')).toHaveCount(0);
    await expect(
      page.getByTestId(`season-match-time-${p3.pk}`),
    ).toHaveAttribute('datetime', /^2020-01-0[56]/);
    await enterSweep(page, p3.pk);

    await openSchedule(page, context, data.users.admin.pk, base);
    const generate = page.getByTestId('season-generate-round-button');
    await expect(generate).toHaveText('Generate round 3');
    await expect(generate).toBeEnabled();
    await generate.click();
    await page.getByTestId('season-generate-round-confirm').click();
    await expect(page.getByTestId('season-schedule-round-3')).toBeVisible();
  });
});
