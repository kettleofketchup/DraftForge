import type { Locator, Page, Route } from '@playwright/test';

import {
  expect,
  loginOrgStaff,
  resetTournamentByKey,
  test,
  type TournamentData,
} from '../../fixtures';
import {
  formatReports,
  loadKnownFindings,
  partitionFindings,
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';

/**
 * Ring audit of the team manage dialog: every tab at phone and desktop widths, at rest and with
 * :focus-visible and :hover forced. The `team_management` fixture is reset once and no team
 * action runs; the history tab gets a stubbed page so its focusable badges and pager render.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();
const KEY = 'team_management';

type Vp = '375x667' | '1024x768' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1024x768': { width: 1024, height: 768 },
  '1440x900': { width: 1440, height: 900 },
};

type Tab = 'roster' | 'history';

interface ManageCase {
  name: string;
  team: string;
  tab: Tab;
  /** Defaults to phone and wide desktop. */
  viewports?: Vp[];
}

const CASES: ManageCase[] = [
  // Bravo has a stand-in row; Ghost's captain is on no team, so it shows the leadership alert.
  { name: 'roster', team: 'TM Bravo', tab: 'roster' },
  { name: 'roster-leadership', team: 'TM Ghost', tab: 'roster' },
  {
    name: 'history',
    team: 'TM Bravo',
    tab: 'history',
    viewports: ['375x667', '1024x768', '1440x900'],
  },
];

const person = (pk: number, username: string): Record<string, unknown> => ({
  pk,
  username,
  nickname: null,
  avatar: null,
  discordId: null,
  discordNickname: null,
  positions: {
    pk,
    carry: 0,
    mid: 0,
    offlane: 0,
    soft_support: 0,
    hard_support: 0,
  },
  steam_account_id: null,
  avatarUrl: null,
});

const SNAPSHOT = {
  name: 'TM Bravo',
  captain_id: 1,
  deputy_captain_id: null,
  member_ids: [1, 2, 3, 4, 5],
  dropin_ids: [] as number[],
  left_ids: [] as number[],
};

function historyPage(teamPk: number): Record<string, unknown> {
  const row = (
    id: number,
    extra: Record<string, unknown>,
  ): Record<string, unknown> => ({
    id,
    action: 'add_standin',
    via: 'web',
    actor: person(1, 'tm_fixture_staff'),
    target: person(6, 'tm_fixture_standin'),
    reason: 'cover for a missing player',
    override_rules: [],
    details: {
      before: SNAPSHOT,
      after: { ...SNAPSHOT, dropin_ids: [6] },
    },
    team_name: 'TM Bravo',
    team_id: teamPk,
    created_at: '2026-11-19T22:55:33.228529Z',
    before_state_id: null,
    after_state_id: null,
    state_availability: 'unavailable_pre_capture',
    ...extra,
  });
  return {
    count: 60,
    next: `/api/teams/${teamPk}/history/?page=3`,
    previous: `/api/teams/${teamPk}/history/?page=1`,
    results: [
      row(2, {
        before_state_id: '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2b00',
        after_state_id: '6f1c1c84-5b5e-4f4e-9a65-6f0a8f1f2b01',
        state_availability: 'recorded',
        override_rules: ['team_standin_cap'],
        details: {
          before: SNAPSHOT,
          after: { ...SNAPSHOT, dropin_ids: [6] },
          violations: [
            {
              code: 'team_standin_cap',
              rule: 'override-warning',
              message: 'The team already has 1 stand-ins (limit 1).',
            },
          ],
        },
      }),
      row(1, { action: 'mark_dropout', target: person(5, 'tm_fixture_m5') }),
    ],
  };
}

let tournament: TournamentData;

function teamPk(name: string): number {
  const team = tournament.teams.find((t) => t.name === name);
  if (!team) throw new Error(`Team ${name} missing from ${KEY}`);
  return team.pk;
}

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  try {
    // Reset-only fixture: tournament-by-key does not map it, and a reset gives known rosters.
    const data = await resetTournamentByKey(ctx, KEY);
    if (!data) throw new Error(`Could not reset ${KEY}`);
    tournament = data;
  } finally {
    await ctx.close();
  }
});

async function openManage(page: Page, name: string): Promise<Locator> {
  const pk = teamPk(name);
  // The tab strip is hidden on phones; the teams route opens the tab directly.
  await page.goto(`/tournament/${tournament.pk}/teams`);
  await page
    .getByTestId('teamsTabContent')
    .waitFor({ state: 'visible', timeout: 15_000 });
  const managed = page.waitForResponse(
    (r) =>
      r.request().method() === 'GET' &&
      new URL(r.url()).pathname === `/api/teams/${pk}/`,
  );
  await page
    .getByTestId(`completed-team-card-${pk}`)
    .getByTestId('team-card-name')
    .click();
  const modal = page.getByTestId('team-modal');
  await expect(modal).toBeVisible();
  await managed;
  await modal.getByTestId('team-manage-button').click();
  const dialog = page.getByTestId('team-manage-dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByTestId('team-roster-table')).toBeVisible();
  return dialog;
}

/** Each control fits within the dialog's horizontal bounds without sideways scrolling. */
async function expectInsideDialog(
  dialog: Locator,
  controls: Locator[],
): Promise<void> {
  const frame = await dialog.boundingBox();
  expect(frame).not.toBeNull();
  for (const control of controls) {
    const box = await control.boundingBox();
    expect(box, String(control)).not.toBeNull();
    expect(box!.x, String(control)).toBeGreaterThanOrEqual(frame!.x);
    expect(box!.x + box!.width, String(control)).toBeLessThanOrEqual(
      frame!.x + frame!.width,
    );
  }
}

test.describe('team manage dialog ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginOrgStaff(context);
  });

  for (const c of CASES) {
    for (const vp of c.viewports ?? (['375x667', '1440x900'] as Vp[])) {
      test(`${c.name} at ${vp} has no clipped rings or outlines`, async ({
        page,
      }) => {
        test.setTimeout(90_000);
        await page.route('**/api/teams/*/history/**', (route: Route) =>
          route.fulfill({
            json: historyPage(teamPk(c.team)),
          }),
        );
        await page.setViewportSize(SIZES[vp]);
        const dialog = await openManage(page, c.team);
        await prepareLayoutProbe(page);
        if (c.tab === 'history') {
          await dialog.getByTestId('team-manage-tab-history').click();
          await expect(dialog.getByTestId('team-history-row')).toHaveCount(2);
          await expect(dialog.getByTestId('team-history-next')).toBeEnabled();
          await expect(
            dialog.getByTestId('team-history-state-after'),
          ).toBeVisible();
          await expect(
            dialog.getByTestId('team-history-state-unavailable'),
          ).toBeVisible();
          await expectInsideDialog(dialog, [
            dialog.getByTestId('team-history-state-before'),
            dialog.getByTestId('team-history-state-after'),
            dialog.getByTestId('team-history-state-unavailable'),
          ]);
        }
        await page.waitForLoadState('networkidle');
        await dialog.evaluate((el) => el.setAttribute('data-ring-root', ''));

        const rings = await sweepRings(page, {
          root: '[data-ring-root]',
          exclude: '',
        });
        const reports = [ringOnlyReport(SIZES[vp], rings)];
        const { fresh, matched, stale } = partitionFindings(
          reports,
          `dialog:team-manage-${c.name}`,
          KNOWN,
        );
        expect(
          stale.filter((s) => s.viewport === vp),
          'stale quarantine entries no longer fire; delete them from ' +
            'frontend/tests/playwright/layout-known-findings.json',
        ).toEqual([]);
        expect(fresh, `${c.name}\n${formatReports(reports, matched)}`).toEqual(
          [],
        );
      });
    }
  }
});
