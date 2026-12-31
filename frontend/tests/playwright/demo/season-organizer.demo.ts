/**
 * Season Organizer Demo - Video Recording
 *
 * A league admin runs a Bo3 season end to end:
 *   1. Enable seasons in Edit League
 *   2. Create a Bo3 season with a weekly Wednesday slot, 5-7 player rosters,
 *      a team MMR total cap and a maximum player MMR
 *   3. Open registration, approve the registered teams; one team is over the
 *      total cap, so its roster is checked and it is approved anyway
 *   4. Close registration and start the regular season (schedule generated)
 *   5. Review a captain-reported 2-1 game by game, then confirm it
 *   6. Correct a disputed result game by game
 *   7. Show standings, start the playoffs
 *
 * Output: season_organizer.webm (1200x800)
 * Pipeline: just demo::season-organizer → just demo::trim --metadata-only → just demo::gifs
 */

import {
  chromium,
  expect,
  test,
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

const VIDEO_OUTPUT_DIR = 'demo-results/videos/season_organizer';
const DEMO_METADATA_FILE = 'demo-results/videos/season_organizer.demo.yaml';
const VIDEO_NAME = 'season_organizer.webm';
const WIDTH = 1200;
const HEIGHT = 800;
const SEASON_NAME = 'Winter Season';
const WEDNESDAY = '3';
const REPORTED_STEAM_IDS = ['7712345678', '7712345679', '7712345680'];
const REPORTED_SIDES = ['a', 'b', 'a'] as const;
const CORRECTION_STEAM_ID = '7712345682';
const TEAM_MMR_TOTAL_CAP = '25000';
const PLAYER_MMR_CAP = '6500';

/** Smoothly scroll an element to the middle of its scroll container. */
async function reveal(page: Page, locator: Locator): Promise<void> {
  await locator.evaluate((el) =>
    el.scrollIntoView({ behavior: 'smooth', block: 'center' }),
  );
  await page.waitForTimeout(700);
}

async function pickOption(
  page: Page,
  field: string,
  value: string,
): Promise<void> {
  const trigger = page.getByTestId(`season-form-${field}`);
  await reveal(page, trigger);
  await demoClick(page, trigger, 400);
  const option = page.getByTestId(`season-form-${field}-option-${value}`);
  await expect(option).toBeVisible();
  await page.waitForTimeout(500);
  await demoClick(page, option, 300);
  await expect(option).toHaveCount(0);
}

async function typeNumber(
  page: Page,
  field: string,
  value: string,
): Promise<void> {
  const input = page.getByTestId(`season-form-${field}`);
  await reveal(page, input);
  await input.fill('');
  await demoType(page, input, value, 120);
  await expect(input).toHaveValue(value);
}

async function transition(
  page: Page,
  to: string,
  label: string,
): Promise<void> {
  await demoClick(page, page.getByTestId(`season-transition-${to}`));
  await expect(page.getByTestId('season-transition-dialog')).toBeVisible();
  await page.waitForTimeout(1500);
  await demoClick(page, page.getByTestId('season-transition-confirm'), 300);
  await expect(page.getByTestId('season-lifecycle-status')).toHaveText(label);
  await expect(page.getByTestId('season-transition-dialog')).toHaveCount(0);
  await page.waitForTimeout(1200);
}

async function openTab(page: Page, tab: string): Promise<void> {
  await demoClick(page, page.getByTestId(`season-tab-${tab}`), 400);
  await expect(page).toHaveURL(new RegExp(`/${tab}$`));
}

async function reloadReady(page: Page): Promise<void> {
  await page.reload();
  await waitForHydration(page);
  await waitForDemoReady(page, { timeout: 15000 });
}

test.describe('Season Organizer Demo', () => {
  test('An admin runs a Bo3 league season end to end', async ({ request }) => {
    test.setTimeout(420_000);

    const data = await resetSeasonDemo(request, 'demo_organizer');
    const leagueUrl = `${BASE_URL}/leagues/${data.league_pk}`;

    const startsAt = new Date();
    startsAt.setUTCHours(18, 0, 0, 0);
    startsAt.setUTCDate(startsAt.getUTCDate() - 22);
    const startsAtInput = utcLocalInput(startsAt);

    const videoDir = path.resolve(process.cwd(), VIDEO_OUTPUT_DIR);
    fs.mkdirSync(videoDir, { recursive: true });

    const browser = await chromium.launch({
      headless: true,
      slowMo: 100,
      executablePath:
        process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
      args: [
        '--no-sandbox',
        '--disable-setuid-sandbox',
        '--disable-dev-shm-usage',
        '--disable-gpu',
        `--window-size=${WIDTH},${HEIGHT}`,
      ],
    });
    const recordingStart = Date.now();
    const context = await browser.newContext({
      ignoreHTTPSErrors: true,
      timezoneId: 'UTC',
      viewport: { width: WIDTH, height: HEIGHT },
      recordVideo: { dir: videoDir, size: { width: WIDTH, height: HEIGHT } },
    });
    await context.addInitScript(cursorInitScript);
    await context.addInitScript(() => {
      (window as Window & { playwright?: boolean }).playwright = true;
    });
    await loginAsUser(context, data.users.admin.pk);
    const page = await context.newPage();

    // 1. Enable seasons on the league
    console.log('Step 1: Enable seasons');
    await page.goto(leagueUrl);
    await waitForHydration(page);
    await waitForDemoReady(page, { timeout: 15000 });
    writeDemoMetadata(DEMO_METADATA_FILE, {
      organizer: {
        video: VIDEO_NAME,
        trim_start_seconds: (Date.now() - recordingStart) / 1000,
      },
    });
    await expect(page.getByTestId('league-tab-seasons')).toHaveCount(0);
    await page.waitForTimeout(1500);

    await demoClick(page, page.getByTestId('edit-league-button'));
    const editModal = page.getByTestId('edit-league-modal');
    await expect(editModal).toBeVisible();
    await page.waitForTimeout(800);
    const option = page.getByTestId('league-seasons-option');
    await reveal(page, option);
    await moveTo(page, option, 400);
    await page.waitForTimeout(800);
    const toggle = page.getByTestId('league-seasons-enabled');
    await expect(toggle).toHaveAttribute('aria-checked', 'false');
    await demoClick(page, toggle, 300);
    await expect(toggle).toHaveAttribute('aria-checked', 'true');
    await expect(page.getByText('Seasons enabled')).toBeVisible();
    await page.waitForTimeout(1500);
    await demoClick(page, editModal.getByTestId('modal-cancel-button'), 400);
    await expect(editModal).toHaveCount(0);
    const seasonsTab = page.getByTestId('league-tab-seasons');
    await expect(seasonsTab).toBeVisible();
    await page.waitForTimeout(800);

    // 2. Create a Bo3 season
    console.log('Step 2: Create the season');
    await demoClick(page, seasonsTab);
    await expect(page.getByTestId('seasons-empty')).toBeVisible();
    await page.waitForTimeout(1000);
    await demoClick(page, page.getByTestId('season-new'));
    await expect(page.getByTestId('season-form-dialog')).toBeVisible();
    await page.waitForTimeout(600);

    await demoType(page, page.getByTestId('season-form-name'), SEASON_NAME);
    const startsInput = page.getByTestId('season-form-season_starts_at');
    await reveal(page, startsInput);
    await expect(
      page.getByTestId('season-form-season_starts_at-tz'),
    ).toHaveText(/UTC/);
    await demoFill(page, startsInput, startsAtInput);

    await typeNumber(page, 'roster_min', '5');
    await typeNumber(page, 'roster_max', '7');
    await typeNumber(page, 'team_mmr_total_cap', TEAM_MMR_TOTAL_CAP);
    await typeNumber(page, 'player_mmr_cap', PLAYER_MMR_CAP);
    await page.waitForTimeout(800);

    await pickOption(page, 'format', 'single_round_robin');
    await pickOption(page, 'match_best_of', '3');
    await expect(page.getByTestId('season-form-match_best_of')).toHaveText(
      'Bo3',
    );

    await pickOption(page, 'match_weekday', WEDNESDAY);
    await expect(page.getByTestId('season-form-match_weekday')).toHaveText(
      'Wednesday',
    );
    const matchTime = page.getByTestId('season-form-match_time');
    await reveal(page, matchTime);
    await demoFill(page, matchTime, '19:00', 600);

    await pickOption(page, 'playoff_size', '4');
    await expect(page.getByTestId('season-form-playoff_size')).toHaveText(
      'Top 4',
    );
    const playoffBestOf = page.getByTestId('season-form-playoff_best_of');
    await expect(playoffBestOf).toHaveText('Bo3');
    await moveTo(page, playoffBestOf, 400);
    await page.waitForTimeout(1500);

    await demoClick(page, page.getByTestId('season-form-submit'), 400);
    await expect(page).toHaveURL(
      new RegExp(`/leagues/${data.league_pk}/seasons/\\d+/manage$`),
    );
    await expect(page.getByTestId('season-lifecycle-status')).toHaveText(
      'Draft',
    );
    await waitForDemoReady(page, { timeout: 15000 });
    await page.waitForTimeout(1500);

    // 3. Open registration
    console.log('Step 3: Open registration');
    await transition(page, 'registration_open', 'Registration open');

    // 4. Teams register off camera; approve them
    console.log('Step 4: Approve the registered teams');
    const { team_pks: teamPks } = await seasonDemoStep(
      request,
      'demo_organizer',
      'register_teams',
    );
    expect(teamPks).toHaveLength(4);
    await reloadReady(page);
    const approvals = page.getByTestId('season-approvals');
    await reveal(page, approvals);
    for (const pk of teamPks) {
      await expect(
        page.getByTestId(`season-approval-approve-${pk}`),
      ).toBeVisible();
      await expect(page.getByTestId(`season-approval-mmr-${pk}`)).toContainText(
        `/ cap ${TEAM_MMR_TOTAL_CAP}`,
      );
    }
    const overTeamPk = teamPks[3];
    const fitTeamPks = teamPks.slice(0, 3);
    for (const pk of fitTeamPks) {
      await expect(
        page.getByTestId(`season-approval-mmr-${pk}`),
      ).not.toContainText('Over by');
    }
    const overMmr = page.getByTestId(`season-approval-mmr-${overTeamPk}`);
    await expect(overMmr).toContainText(
      `Total 27300 / cap ${TEAM_MMR_TOTAL_CAP}`,
    );
    await expect(overMmr).toContainText('Over by 2300');
    await expect(overMmr).toContainText(`/ ${PLAYER_MMR_CAP}`);
    await page.waitForTimeout(1000);
    for (const pk of teamPks) {
      await moveTo(page, page.getByTestId(`season-approval-mmr-${pk}`), 400);
      await page.waitForTimeout(500);
    }
    await page.waitForTimeout(1000);

    // The over-cap team's roster, with each player's MMR
    await demoClick(
      page,
      page
        .getByTestId(`season-approval-row-${overTeamPk}`)
        .locator('td')
        .first(),
      400,
    );
    const rosterDialog = page.getByTestId('season-team-roster-dialog');
    await expect(rosterDialog).toBeVisible();
    const rosterRows = rosterDialog
      .getByTestId('season-roster-list')
      .locator('li');
    await expect(rosterRows).toHaveCount(5);
    await expect(
      rosterDialog.getByTestId(/^season-roster-member-mmr-\d+$/),
    ).toHaveCount(5);
    const rosterSummary = rosterDialog.getByTestId('season-roster-mmr-summary');
    await expect(rosterSummary).toContainText(
      `Team MMR 27300 / ${TEAM_MMR_TOTAL_CAP}`,
    );
    await expect(rosterSummary).toContainText('Over by 2300');
    await page.waitForTimeout(800);
    for (let i = 0; i < 5; i++) {
      await moveTo(page, rosterRows.nth(i), 300);
      await page.waitForTimeout(350);
    }
    await moveTo(page, rosterSummary, 400);
    await page.waitForTimeout(2000);
    await page.keyboard.press('Escape');
    await expect(rosterDialog).toHaveCount(0);
    await page.waitForTimeout(600);

    for (const pk of fitTeamPks) {
      const approve = page.getByTestId(`season-approval-approve-${pk}`);
      await demoClick(page, approve, 400);
      await expect(approve).toHaveCount(0);
      await page.waitForTimeout(600);
    }

    // Over the total cap: approve, read the warning, approve anyway
    await demoClick(
      page,
      page.getByTestId(`season-approval-approve-${overTeamPk}`),
      400,
    );
    const anywayDialog = page.getByTestId('season-approve-anyway-dialog');
    await expect(anywayDialog).toBeVisible();
    await expect(anywayDialog).toContainText(
      `total 27300 MMR, above the team cap of ${TEAM_MMR_TOTAL_CAP}.`,
    );
    await page.waitForTimeout(2500);
    await demoClick(page, page.getByTestId('season-approve-anyway'), 400);
    await expect(anywayDialog).toHaveCount(0);
    await expect(page.getByText(/ approved$/).last()).toBeVisible();
    await expect(approvals).toHaveCount(0);
    await page.waitForTimeout(800);

    // 5. Close registration, start the regular season, show the schedule
    console.log('Step 5: Start the regular season');
    await reveal(page, page.getByTestId('season-lifecycle'));
    await transition(page, 'registration_closed', 'Registration closed');
    await transition(page, 'regular_season', 'Regular season');

    await openTab(page, 'schedule');
    for (const round of [1, 2, 3]) {
      const section = page.getByTestId(`season-schedule-round-${round}`);
      await expect(section).toContainText(`Week ${round}`);
      await expect(section.getByTestId(/^season-match-\d+$/)).toHaveCount(2);
      await expect(section).toContainText('Bo3');
    }
    await page.waitForTimeout(1000);
    await reveal(page, page.getByTestId('season-schedule-round-3'));
    await page.waitForTimeout(1200);
    await reveal(page, page.getByTestId('season-schedule-round-1'));
    await page.waitForTimeout(800);

    // 6. Captains report off camera
    console.log('Step 6: Reported results arrive');
    const reports = await seasonDemoStep(
      request,
      'demo_organizer',
      'report_round_one',
    );
    const confirmPk = reports.confirm_pk;
    const disputePk = reports.dispute_pk;
    const confirmTeams = reports.matches[String(confirmPk)];
    const disputeTeams = reports.matches[String(disputePk)];
    await reloadReady(page);
    const queue = page.getByTestId('season-reported-queue');
    await expect(queue).toBeVisible();
    await expect(queue.getByTestId(/^season-reported-row-\d+$/)).toHaveCount(2);
    await expect(
      page.getByTestId(`season-reported-response-${confirmPk}`),
    ).toContainText('Acknowledged');
    await expect(
      page.getByTestId(`season-reported-response-${disputePk}`),
    ).toContainText('Disputed');
    await moveTo(page, page.getByTestId(`season-reported-row-${confirmPk}`));
    await page.waitForTimeout(1000);
    await moveTo(
      page,
      page.getByTestId(`season-reported-response-${disputePk}`),
    );
    await page.waitForTimeout(1500);

    // 7. Review the acknowledged report game by game, then confirm it
    console.log('Step 7: Review and confirm the 2-1');
    await demoClick(
      page,
      page.getByTestId(`season-reported-result-${confirmPk}`),
    );
    const resultDialog = page.getByTestId('season-staff-result-dialog');
    await expect(resultDialog).toBeVisible();
    await expect(resultDialog).toContainText(confirmTeams.team_a);
    await expect(resultDialog).toContainText(confirmTeams.team_b);
    await page.waitForTimeout(800);
    for (const [i, side] of REPORTED_SIDES.entries()) {
      const n = i + 1;
      const winner = page.getByTestId(`season-staff-result-game-${n}-${side}`);
      await expect(winner).toHaveAttribute('data-state', 'on');
      const steam = page.getByTestId(`season-staff-result-game-${n}-steam`);
      await expect(steam).toHaveValue(REPORTED_STEAM_IDS[i]);
      await moveTo(page, winner, 400);
      await page.waitForTimeout(500);
      await moveTo(page, steam, 300);
      await page.waitForTimeout(500);
    }
    await demoClick(page, resultDialog.getByTestId('modal-cancel-button'), 400);
    await expect(resultDialog).toHaveCount(0);

    await demoClick(
      page,
      page.getByTestId(`season-reported-confirm-${confirmPk}`),
    );
    await expect(
      page.getByTestId('season-confirm-report-dialog'),
    ).toBeVisible();
    const description = page.getByTestId('season-confirm-report-description');
    await expect(description).toContainText(confirmTeams.team_a);
    await expect(description).toContainText(confirmTeams.team_b);
    await expect(description).toContainText('2–1');
    await expect(description).toContainText('The opponent acknowledged it.');
    await page.waitForTimeout(1500);
    await demoClick(
      page,
      page.getByTestId('season-confirm-report-confirm'),
      300,
    );
    await expect(page.getByText('Result confirmed')).toBeVisible();
    await expect(
      page.getByTestId(`season-match-status-${confirmPk}`),
    ).toHaveText('Completed');
    await expect(
      page.getByTestId(`season-match-score-${confirmPk}`),
    ).toHaveText('2–1');
    await moveTo(page, page.getByTestId(`season-match-${confirmPk}`), 600);
    await page.waitForTimeout(1500);

    // 8. Correct the disputed report game by game
    console.log('Step 8: Correct the dispute');
    await reveal(page, queue);
    await demoClick(
      page,
      page.getByTestId(`season-reported-confirm-${disputePk}`),
    );
    await expect(description).toContainText('The opponent disputes it');
    await page.waitForTimeout(2000);
    await demoClick(
      page,
      page
        .getByTestId('season-confirm-report-dialog')
        .getByRole('button', { name: 'Cancel' }),
      300,
    );
    await expect(page.getByTestId('season-confirm-report-dialog')).toHaveCount(
      0,
    );

    await demoClick(
      page,
      page.getByTestId(`season-reported-result-${disputePk}`),
    );
    await expect(resultDialog).toBeVisible();
    await expect(resultDialog).toContainText(disputeTeams.team_a);
    await expect(
      page.getByTestId('season-staff-result-game-2-a'),
    ).toHaveAttribute('data-state', 'on');
    await page.waitForTimeout(800);
    await demoClick(
      page,
      page.getByTestId('season-staff-result-game-2-b'),
      400,
    );
    await expect(
      page.getByTestId('season-staff-result-game-2-b'),
    ).toHaveAttribute('data-state', 'on');
    await page.waitForTimeout(500);
    await demoClick(
      page,
      page.getByTestId('season-staff-result-add-game'),
      400,
    );
    const game3a = page.getByTestId('season-staff-result-game-3-a');
    await expect(game3a).toBeVisible();
    await demoClick(page, game3a, 400);
    await expect(game3a).toHaveAttribute('data-state', 'on');
    const steam3 = page.getByTestId('season-staff-result-game-3-steam');
    await demoType(page, steam3, CORRECTION_STEAM_ID);
    await expect(steam3).toHaveValue(CORRECTION_STEAM_ID);
    await page.waitForTimeout(1500);
    await demoClick(page, page.getByTestId('season-staff-result-submit'), 400);
    await expect(resultDialog).toHaveCount(0);
    await expect(page.getByText('Result saved')).toBeVisible();
    await expect(
      page.getByTestId(`season-match-status-${disputePk}`),
    ).toHaveText('Completed');
    await expect(
      page.getByTestId(`season-match-score-${disputePk}`),
    ).toHaveText('2–1');
    await expect(queue.getByTestId(/^season-reported-row-\d+$/)).toHaveCount(0);
    await moveTo(page, page.getByTestId(`season-match-${disputePk}`), 600);
    await page.waitForTimeout(1500);

    // 9. The rest of the season is played off camera; show standings
    console.log('Step 9: Standings');
    await seasonDemoStep(request, 'demo_organizer', 'finish_regular');
    await reloadReady(page);
    await openTab(page, 'standings');
    const standingRows = page.getByTestId(/^season-standings-\d+-row-\d+$/);
    await expect(standingRows).toHaveCount(4);
    await page.waitForTimeout(1000);
    for (let i = 0; i < 4; i++) {
      await moveTo(page, standingRows.nth(i), 400);
      await page.waitForTimeout(350);
    }
    await page.waitForTimeout(1500);

    // 10. Start the playoffs
    console.log('Step 10: Playoffs');
    await openTab(page, 'manage');
    await transition(page, 'playoffs', 'Playoffs');
    await openTab(page, 'playoffs');
    await expect(page.getByTestId('season-playoffs-round-1')).toContainText(
      'Semifinals',
    );
    await expect(page.getByTestId('season-playoffs-round-2')).toContainText(
      'Final',
    );
    await expect(
      page
        .getByTestId('season-playoffs-round-1')
        .getByTestId(/^season-match-\d+$/),
    ).toHaveCount(2);
    await moveTo(page, page.getByTestId('season-playoffs-round-1'), 600);
    await page.waitForTimeout(1200);
    await moveTo(page, page.getByTestId('season-playoffs-round-2'), 600);
    await page.waitForTimeout(3000);

    console.log('Saving video...');
    await page.close();
    await context.close();
    const newest = fs
      .readdirSync(videoDir)
      .filter((f) => f.endsWith('.webm'))
      .map((f) => ({
        file: path.join(videoDir, f),
        time: fs.statSync(path.join(videoDir, f)).mtimeMs,
      }))
      .sort((a, b) => b.time - a.time)[0];
    expect(newest).toBeDefined();
    saveDemoVideo(newest.file, VIDEO_NAME);
    await browser.close();
  });
});
