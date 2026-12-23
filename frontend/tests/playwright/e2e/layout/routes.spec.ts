import {
  expect,
  loginAdmin,
  loginAsUser,
  test,
  visitAndWaitForHydration,
} from '../../fixtures';
import {
  attachLayoutAudit,
  auditLayout,
  expectLayoutClean,
  loadKnownFindings,
  prepareLayoutProbe,
  trackPageLoads,
} from '../../fixtures/layout';
import { resetSurveyScenario } from '../../fixtures/surveys';
import {
  discoverAuditRoutes,
  discoverRoutePatterns,
  resolveAuditSeed,
  resolveRoutePath,
  ROUTE_SKIPS,
  unresolvedParams,
  type AuditSeed,
} from '../../helpers/audit-routes';

/**
 * Every page route in app/routes.tsx, audited with every layout rule at 375, 768 and 1440 and in
 * every state the walk reaches: scroll positions, tabs, disclosures, dialogs and menus. jsdom has
 * no layout engine, so no unit test can see this class of bug.
 *
 * One test per route, generated at collection from the route config, so CI shards balance.
 * No retries: a layout defect that shows only sometimes is still a defect.
 */
test.describe.configure({ retries: 0 });

// Module scope: a malformed quarantine row fails collection once, not once per route.
const KNOWN = loadKnownFindings();
const ROUTES = discoverAuditRoutes();

/** Per route, across all three viewports; overrunning it records skipped states and fails. */
const ROUTE_BUDGET_MS = 170_000;

test.describe('route discovery guard (@cicd)', () => {
  test('every route has a param resolver or a skip reason', () => {
    const patterns = discoverRoutePatterns();
    expect(patterns.length, 'app/routes.tsx yielded no routes').toBeGreaterThan(
      5,
    );
    const unresolved = patterns
      .filter((p) => !(p in ROUTE_SKIPS))
      .map((p) => ({ route: p, missing: unresolvedParams(p) }))
      .filter((r) => r.missing.length > 0);
    expect(
      unresolved,
      'add a resolver to PARAM_RESOLVERS or a reasoned entry to ROUTE_SKIPS in helpers/audit-routes.ts',
    ).toEqual([]);
    const staleSkips = Object.keys(ROUTE_SKIPS).filter(
      (s) => !patterns.includes(s),
    );
    expect(staleSkips, 'ROUTE_SKIPS names routes that no longer exist').toEqual(
      [],
    );
    for (const [route, reason] of Object.entries(ROUTE_SKIPS)) {
      expect(reason.trim(), `${route} needs a skip reason`).not.toBe('');
    }
  });
});

let seed: AuditSeed;

test.beforeAll(async ({ browser }) => {
  seed = await resolveAuditSeed(browser);
});

test.describe('layout audit (@cicd)', () => {
  test.beforeEach(async ({ context }) => {
    await loginAdmin(context);
  });

  for (const route of ROUTES) {
    test(`${route} has no layout findings in any state`, async ({
      page,
      context,
    }, testInfo) => {
      test.setTimeout(ROUTE_BUDGET_MS + 60_000);
      trackPageLoads(page);
      let routeSeed = seed;
      if (route === '/surveys/:invitationId') {
        // Only this route resets the scenario; parallel audit workers keep their own seeds.
        const survey = await resetSurveyScenario(context.request, 'layout');
        await loginAsUser(context, survey.users.attendee);
        routeSeed = { ...seed, invitationId: survey.invitations.attendee };
        await visitAndWaitForHydration(
          page,
          resolveRoutePath(route, routeSeed),
        );
        await expect(
          page.getByTestId(`survey-question-${survey.question_id}`),
        ).toBeVisible();
      } else {
        await visitAndWaitForHydration(
          page,
          resolveRoutePath(route, routeSeed),
        );
      }
      await prepareLayoutProbe(page);

      const audit = await auditLayout(page, {
        label: route,
        routePattern: route,
        // The navbar's own menus and sheets are walked once, here.
        walkExclude: route === '/' ? '' : undefined,
        budgetMs: ROUTE_BUDGET_MS,
        known: KNOWN,
      });
      await attachLayoutAudit(testInfo, audit);
      expectLayoutClean(audit);
    });
  }
});
