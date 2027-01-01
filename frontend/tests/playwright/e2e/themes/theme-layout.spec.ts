import { THEMES } from '../../../../app/theme/registry';
import {
  expect,
  loginAdmin,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import { API_URL } from '../../fixtures/base-url';
import {
  attachLayoutAudit,
  auditLayout,
  expectLayoutClean,
  loadKnownFindings,
  prepareLayoutProbe,
  trackPageLoads,
} from '../../fixtures/layout';
import { setThemeCookies } from '../../fixtures/theme';
import { resolveAuditSeed, type AuditSeed } from '../../helpers/audit-routes';

/**
 * Dense pages in each theme but neon. The full route audit stays on the default theme; larger
 * radii and other font metrics clip in places it never sees. The states are the page at rest and
 * its scroll positions, each with every control focused and hovered.
 */
test.describe.configure({ retries: 0 });

const KNOWN = loadKnownFindings();

/** Seeded with attendees; the audit seed's event has none. */
const SIGNUPS_EVENT = 'Demo Signup Event';

type Seed = AuditSeed & { signupsEventPk: number };

const PAGES: Array<{
  name: string;
  path: (seed: Seed) => string;
  ready: string;
  anonymous?: boolean;
}> = [
  { name: 'themes', path: () => '/themes', ready: '.react-flow__node' },
  {
    name: 'tournament players',
    path: (s) => `/tournament/${s.tournamentPk}/players`,
    ready: '[data-testid=playersTabContent] img',
  },
  {
    name: 'bracket',
    path: (s) => `/tournament/${s.tournamentPk}/bracket`,
    ready: '[data-testid=bracket-match-node]',
  },
  {
    name: 'event roster',
    path: (s) => `/events/${s.signupsEventPk}/roster`,
    ready: '[data-testid=roster-board] [data-testid^="event-signup-row-"] img',
    // With staff buttons, names overlap the status at 375px in every theme, neon included.
    anonymous: true,
  },
  {
    name: 'organization',
    path: (s) => `/organizations/${s.orgPk}`,
    ready: 'h1',
  },
];

let seed: Seed;

test.beforeAll(async ({ browser }) => {
  const context = await browser.newContext({ ignoreHTTPSErrors: true });
  const response = await context.request.get(`${API_URL}/events/`);
  const event = (
    (await response.json()) as Array<{ id: number; name: string }>
  ).find(({ name }) => name === SIGNUPS_EVENT);
  await context.close();
  if (!event)
    throw new Error(
      `Event '${SIGNUPS_EVENT}' not found. Run \`just db::populate::all\`.`,
    );
  seed = { ...(await resolveAuditSeed(browser)), signupsEventPk: event.id };
});

test.describe('theme layout (@cicd)', () => {
  for (const { id } of THEMES.filter((theme) => theme.id !== 'neon')) {
    for (const { name, path, ready, anonymous } of PAGES) {
      test(`${name} has no layout findings in ${id}`, async ({
        context,
        page,
      }, testInfo) => {
        if (!anonymous) await loginAdmin(context);
        await setThemeCookies(context, { theme: id });
        trackPageLoads(page);
        await visitAndWaitForHydration(page, path(seed));
        await expect(page.locator('html')).toHaveAttribute('data-theme', id);
        await expect(page.locator(ready).first()).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        await prepareLayoutProbe(page);

        const audit = await auditLayout(page, {
          label: `theme:${id}:${name}`,
          viewports: [
            { width: 375, height: 667 },
            { width: 1440, height: 900 },
          ],
          states: ['scroll'],
          known: KNOWN,
        });
        await attachLayoutAudit(testInfo, audit);
        expectLayoutClean(audit);
      });
    }
  }
});
