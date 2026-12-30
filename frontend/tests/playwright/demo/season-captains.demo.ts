/**
 * Season Captains Demo - Side-by-side Video Recording
 *
 * Two captains of a running Bo3 season, recorded side by side:
 *   0. Captain A fills the pending roster for the next season: a player above
 *      the maximum player MMR is refused, a valid player brings it to 5
 *   1. Captain A shows the locked 5-player roster of the running season
 *   2. Both open the schedule
 *   3. Captain A proposes a new time for their rematch
 *   4. Captain B accepts it
 *   5. Captain A reports a 2-1 result game by game with Steam match ids
 *   6. Captain B acknowledges the report
 *   7. Staff confirm it off camera; both see the completed 2-1 and standings
 *
 * Output: season_captain_a.webm, season_captain_b.webm (800x800 each)
 * Pipeline: just demo::season-captains → just demo::trim --metadata-only → just demo::gifs
 */

import {
  chromium,
  expect,
  test,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
} from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { loginAsUser, waitForHydration } from '../fixtures/auth';
import { BASE_URL } from '../fixtures/base-url';
import {
  cursorInitScript,
  demoClick,
  demoFill,
  demoType,
  moveTo,
  saveDemoVideo,
  utcLocalInput,
  writeDemoMetadata,
} from '../fixtures/demo-cursor';
import { waitForDemoReady } from '../fixtures/demo-utils';
import { resetSeasonDemo, seasonDemoStep } from '../fixtures/season-demo';

const VIDEO_OUTPUT_DIR = 'demo-results/videos/season_captains';
const DEMO_METADATA_FILE = 'demo-results/videos/season_captains.demo.yaml';
const VIDEO_A = 'season_captain_a.webm';
const VIDEO_B = 'season_captain_b.webm';
const SIZE = 800;
const DAY_MS = 24 * 60 * 60 * 1000;
const TEAM_MMR_TOTAL_CAP = 25000;
const PLAYER_MMR_CAP = 6500;
const REPORT_GAMES = [
  { side: 'a', steam: '7712345690' },
  { side: 'b', steam: '7712345691' },
  { side: 'a', steam: '7712345692' },
] as const;

interface Captain {
  browser: Browser;
  context: BrowserContext;
  page: Page;
}

const browserOptions = {
  headless: true,
  slowMo: 100,
  executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
  args: [
    '--no-sandbox',
    '--disable-setuid-sandbox',
    '--disable-dev-shm-usage',
    '--disable-gpu',
    `--window-size=${SIZE},${SIZE}`,
  ],
};

/** Smoothly scroll an element to the middle of the viewport. */
async function reveal(page: Page, locator: Locator): Promise<void> {
  await locator.evaluate((el) =>
    el.scrollIntoView({ behavior: 'smooth', block: 'center' }),
  );
  await page.waitForTimeout(700);
}

async function gotoReady(page: Page, url: string): Promise<void> {
  await page.goto(url);
  await waitForHydration(page);
  await waitForDemoReady(page, { timeout: 15000 });
}

async function reloadReady(page: Page): Promise<void> {
  await page.reload();
  await waitForHydration(page);
  await waitForDemoReady(page, { timeout: 15000 });
}

async function expectMatchTime(
  page: Page,
  matchPk: number,
  at: Date,
): Promise<void> {
  const time = page.getByTestId(`season-match-time-${matchPk}`);
  await expect
    .poll(async () => {
      const iso = await time.getAttribute('datetime');
      return iso ? new Date(iso).getTime() : null;
    })
    .toBe(at.getTime());
}

async function newCaptainContext(
  browser: Browser,
  storageState: Awaited<ReturnType<BrowserContext['storageState']>>,
): Promise<BrowserContext> {
  const context = await browser.newContext({
    ignoreHTTPSErrors: true,
    timezoneId: 'UTC',
    viewport: { width: SIZE, height: SIZE },
    storageState,
    recordVideo: {
      dir: path.resolve(process.cwd(), VIDEO_OUTPUT_DIR),
      size: { width: SIZE, height: SIZE },
    },
  });
  await context.addInitScript(cursorInitScript);
  await context.addInitScript(() => {
    (window as Window & { playwright?: boolean }).playwright = true;
  });
  return context;
}

async function loggedInState(
  browser: Browser,
  userPk: number,
): Promise<Awaited<ReturnType<BrowserContext['storageState']>>> {
  const setup = await browser.newContext({
    ignoreHTTPSErrors: true,
    viewport: { width: SIZE, height: SIZE },
  });
  await loginAsUser(setup, userPk);
  const state = await setup.storageState();
  await setup.close();
  return state;
}

test.describe('Season Captains Demo', () => {
  let captainA: Captain | null = null;
  let captainB: Captain | null = null;

  test.afterAll(async () => {
    const pathA = await captainA?.page.video()?.path();
    const pathB = await captainB?.page.video()?.path();
    for (const captain of [captainA, captainB]) {
      await captain?.page.close().catch(() => {});
      await captain?.context.close().catch(() => {});
      await captain?.browser.close().catch(() => {});
    }
    if (pathA) saveDemoVideo(pathA, VIDEO_A);
    if (pathB) saveDemoVideo(pathB, VIDEO_B);
  });

  test('Two captains fill a roster, reschedule, report and acknowledge a Bo3', async ({
    request,
  }) => {
    test.setTimeout(600_000);

    const data = await resetSeasonDemo(request, 'demo_captains');
    const { teams, users, match_pks: matchPks } = data;
    const leagueUrl = `${BASE_URL}/leagues/${data.league_pk}`;
    const winterUrl = `${leagueUrl}/seasons/${data.season_pk}`;
    const springUrl = `${leagueUrl}/seasons/${data.registration_season_pk}`;

    const defaultSlot = new Date(data.reschedule_default_slot_at);
    const newTime = new Date(defaultSlot.getTime() + DAY_MS);
    const newTimeInput = utcLocalInput(newTime);

    fs.mkdirSync(path.resolve(process.cwd(), VIDEO_OUTPUT_DIR), {
      recursive: true,
    });

    // Phase 1: log both captains in without recording
    const browserA = await chromium.launch(browserOptions);
    const browserB = await chromium.launch(browserOptions);
    const stateA = await loggedInState(browserA, users.captainA.pk);
    const stateB = await loggedInState(browserB, users.captainB.pk);

    // Phase 2: recorded contexts, each with its own clock
    const startA = Date.now();
    const contextA = await newCaptainContext(browserA, stateA);
    const startB = Date.now();
    const contextB = await newCaptainContext(browserB, stateB);
    const pageA = await contextA.newPage();
    const pageB = await contextB.newPage();
    captainA = { browser: browserA, context: contextA, page: pageA };
    captainB = { browser: browserB, context: contextB, page: pageB };

    // 0. A fills the pending Spring Cup roster; B opens Winter Cup
    console.log('Step 0: Captain A fills the next season roster');
    await Promise.all([
      gotoReady(pageA, `${springUrl}/overview`),
      gotoReady(pageB, `${winterUrl}/overview`),
    ]);
    const shown = Date.now();
    writeDemoMetadata(DEMO_METADATA_FILE, {
      captain_a: {
        video: VIDEO_A,
        trim_start_seconds: (shown - startA) / 1000,
      },
      captain_b: {
        video: VIDEO_B,
        trim_start_seconds: (shown - startB) / 1000,
      },
    });
    await expect(pageA.getByTestId('season-status')).toHaveText(
      'Registration open',
    );
    await expect(pageB.getByTestId('season-viewer-team')).toContainText(
      teams.captainB,
    );
    const springCard = pageA.getByTestId('season-viewer-team');
    await expect(springCard).toContainText('Pending');
    await expect(pageA.getByTestId('season-roster-editor')).toBeVisible();
    const rosterCount = pageA.getByTestId('season-roster-count');
    await expect(rosterCount).toContainText('4 of 5-7 players');
    await expect(
      pageA.getByTestId(/^season-roster-edit-member-mmr-\d+$/),
    ).toHaveCount(4);
    const springSummary = pageA.getByTestId('season-roster-editor-mmr-summary');
    await expect(springSummary).toContainText(
      `Team MMR 19300 / ${TEAM_MMR_TOTAL_CAP}`,
    );
    await expect(springSummary).toContainText(`Player cap ${PLAYER_MMR_CAP}`);
    const rosterB = pageB.getByTestId('season-viewer-roster-list');
    await expect(rosterB.locator('li')).toHaveCount(5);
    await expect(
      pageB.getByTestId('season-viewer-roster-mmr-summary'),
    ).toContainText(`/ ${TEAM_MMR_TOTAL_CAP}`);
    await pageA.waitForTimeout(1000);
    await Promise.all([
      moveTo(pageA, rosterCount, 500),
      moveTo(pageB, rosterB, 500),
    ]);
    await pageA.waitForTimeout(1000);
    await Promise.all([
      moveTo(pageA, springSummary, 500),
      moveTo(pageB, pageB.getByTestId('season-viewer-roster-mmr-summary'), 500),
    ]);
    await pageA.waitForTimeout(1500);

    const pickerInput = pageA.getByTestId('season-roster-picker-input');
    const freeStar = users.free_star;
    await reveal(pageA, pickerInput);
    await demoType(pageA, pickerInput, freeStar.nickname, 90);
    const starOption = pageA.getByTestId(
      `season-roster-picker-option-${freeStar.pk}`,
    );
    await expect(starOption).toBeVisible();
    await expect(starOption).toContainText('6900 MMR');
    await moveTo(pageA, starOption, 400);
    await pageA.waitForTimeout(1200);
    await demoClick(pageA, starOption, 400);
    const capError = pageA.getByText(
      `has 6900 MMR; the maximum player MMR is ${PLAYER_MMR_CAP}.`,
    );
    await expect(capError).toBeVisible();
    await expect(capError).toContainText(freeStar.nickname);
    await expect(rosterCount).toContainText('4 of 5-7 players');
    await pageA.waitForTimeout(3000);

    const freePlayer = users.free_player;
    await demoType(pageA, pickerInput, freePlayer.nickname, 90);
    const playerOption = pageA.getByTestId(
      `season-roster-picker-option-${freePlayer.pk}`,
    );
    await expect(playerOption).toBeVisible();
    await expect(playerOption).toContainText('2600 MMR');
    await moveTo(pageA, playerOption, 400);
    await pageA.waitForTimeout(1000);
    await demoClick(pageA, playerOption, 400);
    await expect(
      pageA.getByTestId(`season-roster-edit-${freePlayer.pk}`),
    ).toBeVisible();
    await expect(rosterCount).toContainText('5 of 5-7 players');
    await expect(springSummary).toContainText(
      `Team MMR 21900 / ${TEAM_MMR_TOTAL_CAP}`,
    );
    await expect(springSummary).not.toContainText('Over by');
    await moveTo(
      pageA,
      pageA.getByTestId(`season-roster-edit-${freePlayer.pk}`),
      500,
    );
    await pageA.waitForTimeout(1200);
    await reveal(pageA, springSummary);
    await moveTo(pageA, springSummary, 500);
    await pageA.waitForTimeout(2000);

    // 1. A shows the locked Winter Cup roster
    console.log('Step 1: Captain A shows the locked roster');
    await gotoReady(pageA, `${winterUrl}/overview`);
    const teamCardA = pageA.getByTestId('season-viewer-team');
    await expect(teamCardA).toContainText(teams.captainA);
    await expect(pageA.getByTestId('season-roster-lock')).toBeVisible();
    const winterRows = pageA
      .getByTestId('season-viewer-roster-list')
      .locator('li');
    await expect(winterRows).toHaveCount(5);
    await expect(
      pageA.getByTestId(/^season-viewer-roster-member-mmr-\d+$/),
    ).toHaveCount(5);
    const winterSummary = pageA.getByTestId('season-viewer-roster-mmr-summary');
    await expect(winterSummary).toContainText(
      `Team MMR 23400 / ${TEAM_MMR_TOTAL_CAP}`,
    );
    await moveTo(pageA, pageA.getByTestId('season-roster-lock'), 500);
    await pageA.waitForTimeout(1200);
    for (let i = 0; i < 5; i++) {
      await moveTo(pageA, winterRows.nth(i), 300);
      await pageA.waitForTimeout(300);
    }
    await moveTo(pageA, winterSummary, 500);
    await moveTo(pageB, pageB.getByTestId('season-viewer-team'), 600);
    await pageA.waitForTimeout(1500);

    // 2. Both open the schedule
    console.log('Step 2: Both open the schedule');
    await Promise.all([
      demoClick(pageA, pageA.getByTestId('season-tab-schedule'), 400),
      demoClick(pageB, pageB.getByTestId('season-tab-schedule'), 400),
    ]);
    for (const page of [pageA, pageB]) {
      await expect(page).toHaveURL(/\/schedule$/);
      await expect(
        page.getByTestId(`season-match-${matchPks.report}`),
      ).toBeVisible();
      await expect(
        page.getByTestId(`season-match-${matchPks.reschedule}`),
      ).toBeVisible();
    }
    await expect(
      pageA.getByTestId(`season-match-status-${matchPks.report}`),
    ).toHaveText('Scheduled');
    await pageA.waitForTimeout(1000);

    // 3. A proposes a new time for the rematch
    console.log('Step 3: Captain A proposes a new time');
    const rematchA = pageA.getByTestId(`season-match-${matchPks.reschedule}`);
    const rematchB = pageB.getByTestId(`season-match-${matchPks.reschedule}`);
    await Promise.all([reveal(pageA, rematchA), reveal(pageB, rematchB)]);
    await expect(rematchA).toContainText(teams.captainA);
    await expect(rematchA).toContainText(teams.captainB);
    await expectMatchTime(pageA, matchPks.reschedule, defaultSlot);
    await moveTo(
      pageA,
      pageA.getByTestId(`season-match-time-${matchPks.reschedule}`),
      500,
    );
    await pageA.waitForTimeout(1000);

    await demoClick(
      pageA,
      pageA.getByTestId(`season-match-propose-${matchPks.reschedule}`),
    );
    const rescheduleDialog = pageA.getByTestId('season-reschedule-dialog');
    await expect(rescheduleDialog).toBeVisible();
    await expect(rescheduleDialog).toContainText(teams.captainA);
    await expect(rescheduleDialog).toContainText(teams.captainB);
    const at = pageA.getByTestId('season-reschedule-at');
    await expect(at).toHaveValue(utcLocalInput(defaultSlot));
    const windowText = pageA.getByTestId('season-reschedule-window');
    await expect(windowText).toContainText('Allowed between');
    await expect(windowText).toContainText('Times are in UTC.');
    const min = await at.getAttribute('min');
    const max = await at.getAttribute('max');
    expect(min).not.toBeNull();
    expect(max).not.toBeNull();
    expect(newTimeInput > (min ?? '')).toBe(true);
    expect(newTimeInput < (max ?? '')).toBe(true);
    await moveTo(pageA, windowText, 400);
    await pageA.waitForTimeout(1500);
    await demoFill(pageA, at, newTimeInput, 1200);
    await demoClick(pageA, pageA.getByTestId('season-reschedule-submit'), 400);
    await expect(rescheduleDialog).toHaveCount(0);
    const proposalA = pageA.getByTestId(
      `season-match-reschedule-${matchPks.reschedule}`,
    );
    await expect(proposalA).toContainText('Proposed:');
    await expect(
      pageA.getByTestId(
        `season-match-withdraw-reschedule-${matchPks.reschedule}`,
      ),
    ).toBeVisible();
    await moveTo(pageA, proposalA, 500);
    await pageA.waitForTimeout(1500);

    // 4. B checks the schedule and accepts
    console.log('Step 4: Captain B accepts');
    await reloadReady(pageB);
    await reveal(pageB, rematchB);
    const proposalB = pageB.getByTestId(
      `season-match-reschedule-${matchPks.reschedule}`,
    );
    await expect(proposalB).toContainText('Proposed:');
    await moveTo(pageB, proposalB, 500);
    await pageB.waitForTimeout(1500);
    await demoClick(
      pageB,
      pageB.getByTestId(
        `season-match-accept-reschedule-${matchPks.reschedule}`,
      ),
    );
    await expect(pageB.getByText('New time accepted')).toBeVisible();
    await expect(proposalB).toHaveCount(0);
    await expectMatchTime(pageB, matchPks.reschedule, newTime);
    await moveTo(
      pageB,
      pageB.getByTestId(`season-match-time-${matchPks.reschedule}`),
      500,
    );
    await pageB.waitForTimeout(1000);
    await reloadReady(pageA);
    await reveal(pageA, rematchA);
    await expect(proposalA).toHaveCount(0);
    await expectMatchTime(pageA, matchPks.reschedule, newTime);
    await moveTo(
      pageA,
      pageA.getByTestId(`season-match-time-${matchPks.reschedule}`),
      500,
    );
    await pageA.waitForTimeout(1500);

    // 5. A reports 2-1 game by game
    console.log('Step 5: Captain A reports 2-1');
    const reportA = pageA.getByTestId(`season-match-${matchPks.report}`);
    const reportB = pageB.getByTestId(`season-match-${matchPks.report}`);
    await Promise.all([reveal(pageA, reportA), reveal(pageB, reportB)]);
    await pageA.waitForTimeout(600);
    await demoClick(
      pageA,
      pageA.getByTestId(`season-match-report-${matchPks.report}`),
    );
    const reportDialog = pageA.getByTestId('season-report-dialog');
    await expect(reportDialog).toBeVisible();
    await expect(reportDialog).toContainText(
      `${teams.captainA} vs ${teams.captainB} · best of 3`,
    );
    await pageA.waitForTimeout(800);
    for (const [i, game] of REPORT_GAMES.entries()) {
      const n = i + 1;
      if (n === 3) {
        await demoClick(
          pageA,
          pageA.getByTestId('season-report-add-game'),
          400,
        );
      }
      const winner = pageA.getByTestId(`season-report-game-${n}-${game.side}`);
      await expect(winner).toBeVisible();
      await demoClick(pageA, winner, 400);
      await expect(winner).toHaveAttribute('data-state', 'on');
      const steam = pageA.getByTestId(`season-report-game-${n}-steam`);
      await demoType(pageA, steam, game.steam);
      await expect(steam).toHaveValue(game.steam);
      await pageA.waitForTimeout(400);
    }
    await pageA.waitForTimeout(2500);
    await demoClick(pageA, pageA.getByTestId('season-report-submit'), 400);
    await expect(reportDialog).toHaveCount(0);
    await expect(
      pageA.getByTestId(`season-match-status-${matchPks.report}`),
    ).toHaveText('Reported');
    await moveTo(
      pageA,
      pageA.getByTestId(`season-match-score-${matchPks.report}`),
      500,
    );
    await pageA.waitForTimeout(2000);

    // 6. B checks the report and acknowledges it
    console.log('Step 6: Captain B acknowledges');
    await reloadReady(pageB);
    await reveal(pageB, reportB);
    const response = pageB.getByTestId(
      `season-match-response-${matchPks.report}`,
    );
    await expect(response).toContainText(
      `Reported: ${teams.captainA} 2–1 ${teams.captainB}`,
    );
    await moveTo(pageB, response, 500);
    await pageB.waitForTimeout(2000);
    await demoClick(
      pageB,
      pageB.getByTestId(`season-match-acknowledge-${matchPks.report}`),
    );
    await expect(pageB.getByText('Report acknowledged')).toBeVisible();
    await expect(response).toHaveCount(0);
    await pageB.waitForTimeout(1500);

    // 7. Staff confirm off camera; both see the final score
    console.log('Step 7: Result confirmed');
    await seasonDemoStep(request, 'demo_captains', 'confirm_report');
    await Promise.all([reloadReady(pageA), reloadReady(pageB)]);
    for (const page of [pageA, pageB]) {
      const card = page.getByTestId(`season-match-${matchPks.report}`);
      await reveal(page, card);
      await expect(
        page.getByTestId(`season-match-status-${matchPks.report}`),
      ).toHaveText('Completed');
      await expect(
        page.getByTestId(`season-match-score-${matchPks.report}`),
      ).toHaveText('2–1');
    }
    await Promise.all([
      moveTo(
        pageA,
        pageA.getByTestId(`season-match-status-${matchPks.report}`),
        600,
      ),
      moveTo(
        pageB,
        pageB.getByTestId(`season-match-status-${matchPks.report}`),
        600,
      ),
    ]);
    await pageA.waitForTimeout(3000);

    await Promise.all([
      demoClick(pageA, pageA.getByTestId('season-tab-standings'), 500),
      demoClick(pageB, pageB.getByTestId('season-tab-standings'), 500),
    ]);
    for (const page of [pageA, pageB]) {
      await expect(page).toHaveURL(/\/standings$/);
      await expect(
        page.getByTestId(/^season-standings-\d+-row-\d+$/),
      ).toHaveCount(4);
    }
    const rowsA = pageA.getByTestId(/^season-standings-\d+-row-\d+$/);
    const rowsB = pageB.getByTestId(/^season-standings-\d+-row-\d+$/);
    await pageA.waitForTimeout(1000);
    for (let i = 0; i < 4; i++) {
      await Promise.all([
        moveTo(pageA, rowsA.nth(i), 400),
        moveTo(pageB, rowsB.nth(i), 400),
      ]);
      await pageA.waitForTimeout(400);
    }
    await pageA.waitForTimeout(4000);
    console.log('Saving videos...');
  });
});
