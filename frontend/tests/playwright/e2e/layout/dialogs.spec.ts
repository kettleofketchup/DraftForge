import type { Page } from '@playwright/test';

import {
  expect,
  loginAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  formatReports,
  loadKnownFindings,
  partitionFindings,
  prepareLayoutProbe,
  ringOnlyReport,
  sweepRings,
} from '../../fixtures/layout';
import {
  getSignupHistoryData,
  type SignupHistoryData,
} from '../../fixtures/signup-history';

/**
 * The route audit skips dialogs and sheets, and those are where controls sit flush with a
 * scroll container. Each one is opened and swept for rings, outlines and hover/focus growth
 * the container cuts. Viewports are listed per dialog: an opener that only exists at one width
 * is declared, not skipped.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '1024x768' | '1440x900';
const SIZES: Record<Vp, { width: number; height: number }> = {
  '375x667': { width: 375, height: 667 },
  '1024x768': { width: 1024, height: 768 },
  '1440x900': { width: 1440, height: 900 },
};
const BOTH: Vp[] = ['375x667', '1440x900'];

interface DialogCase {
  name: string;
  viewports: Vp[];
  path: (d: SignupHistoryData) => string;
  /** CSS selector; the first visible match opens the dialog. */
  opener: string;
  /** Selectors clicked in order before the opener, e.g. a parent dialog and its tab. */
  steps?: string[];
}

const DIALOGS: DialogCase[] = [
  {
    name: 'signup-history-sheet',
    viewports: BOTH,
    path: (d) => `/events/${d.event_pk}/signups`,
    opener: '[data-testid^="signup-history-btn-user-"]',
  },
  {
    name: 'event-signup',
    viewports: BOTH,
    path: (d) => `/events/${d.event_pk}`,
    opener: '[data-testid="event-signup-btn"]',
  },
  {
    name: 'event-settings',
    viewports: ['1440x900'],
    path: (d) => `/events/${d.event_pk}`,
    opener: '[data-testid="event-edit-btn"]',
  },
  {
    name: 'event-discord-preview',
    viewports: ['1440x900'],
    path: (d) => `/events/${d.event_pk}`,
    steps: [
      '[data-testid="event-edit-btn"]',
      '[data-testid="edit-event-tab-discord"]',
    ],
    opener: '[data-testid="discord-preview-signup_post"]',
  },
  {
    name: 'event-host',
    viewports: BOTH,
    path: (d) => `/events/${d.event_pk}`,
    opener: '[data-testid="event-host-edit-btn"]',
  },
  {
    name: 'event-add-signup',
    viewports: BOTH,
    path: (d) => `/events/${d.event_pk}/signups`,
    opener: '[data-testid="admin-add-signup-btn"]',
  },
  {
    name: 'events-filter-sheet',
    viewports: ['375x667'],
    path: () => '/events',
    opener: '[data-testid="events-filter-btn"]',
  },
  {
    name: 'org-settings',
    // 1024: desktop nav with panels narrower than max-w-4xl, so they reach the viewport edge.
    viewports: ['375x667', '1024x768', '1440x900'],
    path: (d) => `/organizations/${d.org_pk}`,
    opener: '[data-testid="org-settings-button"]',
  },
  {
    name: 'create-organization',
    viewports: BOTH,
    path: () => '/organizations',
    opener: '[data-testid="create-organization-button"]',
  },
  {
    name: 'edit-league',
    viewports: BOTH,
    path: () => '/leagues/1',
    opener: '[data-testid="edit-league-button"]',
  },
  {
    name: 'create-tournament',
    viewports: BOTH,
    path: () => '/tournaments',
    opener: '[data-testid="tournament-create-button"]',
  },
];

let data: SignupHistoryData;

test.beforeAll(async ({ browser }) => {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true });
  data = await getSignupHistoryData(ctx);
  await ctx.close();
});

async function openDialog(
  page: Page,
  opener: string,
  steps: string[] = [],
): Promise<void> {
  for (const step of [...steps, opener]) {
    await page.locator(`${step}:visible`).first().click();
  }
  const dialog = page
    .locator('[role=dialog]:visible, [role=alertdialog]:visible')
    .last();
  await expect(dialog).toBeVisible();
  await page.waitForLoadState('networkidle');
  // The sweep's root: the topmost open dialog, whatever its markup.
  await dialog.evaluate((el) => el.setAttribute('data-ring-root', ''));
  expect(
    await dialog
      .locator('button, a[href], input, select, textarea, [role=combobox]')
      .count(),
    'the dialog has no controls to measure',
  ).toBeGreaterThan(0);
}

test.describe('dialog ring audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const d of DIALOGS) {
    for (const vp of d.viewports) {
      test(`${d.name} at ${vp} has no clipped rings or outlines`, async ({
        page,
      }) => {
        test.setTimeout(90_000);
        await page.setViewportSize(SIZES[vp]);
        await visitAndWaitForHydration(page, d.path(data));
        await prepareLayoutProbe(page);
        await openDialog(page, d.opener, d.steps);

        const rings = await sweepRings(page, {
          root: '[data-ring-root]',
          exclude: '',
        });
        const reports = [ringOnlyReport(SIZES[vp], rings)];
        const { fresh, matched, stale } = partitionFindings(
          reports,
          `dialog:${d.name}`,
          KNOWN,
        );
        expect(
          stale.filter((s) => s.viewport === vp),
          'stale quarantine entries no longer fire; delete them from ' +
            'frontend/tests/playwright/layout-known-findings.json',
        ).toEqual([]);
        expect(fresh, `${d.name}\n${formatReports(reports, matched)}`).toEqual(
          [],
        );
      });
    }
  }
});
