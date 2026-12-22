import type { Page } from '@playwright/test';

import {
  expect,
  loginAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  attachLayoutAudit,
  AUDIT_VIEWPORTS,
  auditLayout,
  expectLayoutClean,
  loadKnownFindings,
  prepareLayoutProbe,
  type Viewport,
} from '../../fixtures/layout';
import {
  getSignupHistoryData,
  type SignupHistoryData,
} from '../../fixtures/signup-history';

/**
 * Dialogs and sheets the route walk cannot open from a route's default state (behind a parent
 * dialog's tab, on a sub-tab, or only at one width), audited with every layout rule. Each is
 * opened fresh at each listed viewport: some swap components between breakpoints.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();

type Vp = '375x667' | '768x1024' | '1024x768' | '1440x900';
const SIZES: Record<Vp, Viewport> = {
  '375x667': { width: 375, height: 667 },
  '768x1024': { width: 768, height: 1024 },
  '1024x768': { width: 1024, height: 768 },
  '1440x900': { width: 1440, height: 900 },
};
const ALL = AUDIT_VIEWPORTS.map((v) => `${v.width}x${v.height}` as Vp);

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
    viewports: ALL,
    path: (d) => `/events/${d.event_pk}/signups`,
    opener: '[data-testid^="signup-history-btn-user-"]',
  },
  {
    name: 'event-signup',
    viewports: ALL,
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
    viewports: ALL,
    path: (d) => `/events/${d.event_pk}`,
    opener: '[data-testid="event-host-edit-btn"]',
  },
  {
    name: 'event-add-signup',
    viewports: ALL,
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
    viewports: ['1024x768', '1440x900'],
    path: (d) => `/organizations/${d.org_pk}`,
    opener: '[data-testid="org-settings-button"]',
  },
  {
    name: 'org-settings-phone',
    viewports: ['375x667'],
    path: (d) => `/organizations/${d.org_pk}`,
    steps: ['[data-testid="org-section-launcher"]'],
    opener: '[data-testid="org-settings-button"]',
  },
  {
    name: 'create-organization',
    viewports: ALL,
    path: () => '/organizations',
    opener: '[data-testid="create-organization-button"]',
  },
  {
    name: 'edit-league',
    viewports: ALL,
    path: () => '/leagues/1',
    opener: '[data-testid="edit-league-button"]',
  },
  {
    name: 'create-tournament',
    viewports: ALL,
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
  // The audit's root: the topmost open dialog, whatever its markup.
  await dialog.evaluate((el) => el.setAttribute('data-dialog-root', ''));
  expect(
    await dialog
      .locator('button, a[href], input, select, textarea, [role=combobox]')
      .count(),
    'the dialog has no controls to measure',
  ).toBeGreaterThan(0);
}

test.describe('dialog layout audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const d of DIALOGS) {
    for (const vp of d.viewports) {
      test(`${d.name} at ${vp} has no layout findings`, async ({
        page,
      }, testInfo) => {
        test.setTimeout(120_000);
        await page.setViewportSize(SIZES[vp]);
        await visitAndWaitForHydration(page, d.path(data));
        await prepareLayoutProbe(page);
        await openDialog(page, d.opener, d.steps);

        const audit = await auditLayout(page, {
          label: `dialog:${d.name}`,
          root: '[data-dialog-root]',
          viewports: [SIZES[vp]],
          // Nested dialogs are cases of their own; Escape would close the parent too.
          states: ['scroll', 'tab', 'collapse', 'menu'],
          known: KNOWN.filter((k) => k.viewport === vp),
        });
        await attachLayoutAudit(testInfo, audit);
        expectLayoutClean(audit);
      });
    }
  }
});
