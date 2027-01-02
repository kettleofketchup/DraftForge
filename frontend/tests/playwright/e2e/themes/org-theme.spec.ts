/**
 * Organization themes on the pages of what they own. Read-only: it uses the
 * themed and the plain organization and never saves or resets a theme.
 */

import type { BrowserContext, Locator, Page, Route } from '@playwright/test';

import { DEFAULT_THEME_ID, type ThemeId } from '../../../../app/theme/registry';
import {
  expect,
  loginAsUser,
  openActivityHarness,
  setupDiscordActivity,
  test,
} from '../../fixtures';
import { getOrgThemeData, type OrgThemeData } from '../../fixtures/org-theme';
import {
  rawHtml,
  recordHtmlTheme,
  setThemeCookies,
  waitForHtmlHydration,
  type HtmlThemeSample,
} from '../../fixtures/theme';

/** THEMED_THEME in backend/tests/data/org_theme.py. */
const ORG_BASE: ThemeId = 'aegis';
const ORG_FILL = 'rgb(15 118 110)';
const VIEWER: ThemeId = 'tidal';
const THEMED_CUP = 'Theme Showcase Cup';
const PLAIN_CUP = 'Theme Plain Cup';

const html = (page: Page) => page.locator('html');

const variable = (target: Locator, name: string) =>
  target.evaluate(
    (el, property) => getComputedStyle(el).getPropertyValue(property).trim(),
    name,
  );

const entityPages = (data: OrgThemeData) => ({
  organization: `/organizations/${data.themed_org_pk}`,
  league: `/leagues/${data.league_pk}`,
  event: `/events/${data.event_pk}`,
  tournament: `/tournament/${data.tournament_pk}`,
  'hero draft': `/herodraft/${data.herodraft_pk}`,
});

async function openPage(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await waitForHtmlHydration(page);
}

/** Client navigation without depending on a link between the two pages. */
const clientGo = (page: Page, path: string) =>
  page.evaluate(
    (to) =>
      (
        window as unknown as {
          __reactRouterDataRouter: { navigate(to: string): Promise<void> };
        }
      ).__reactRouterDataRouter.navigate(to),
    path,
  );

async function expectOrgTheme(page: Page): Promise<void> {
  await expect(html(page)).toHaveAttribute('data-theme', ORG_BASE);
  await expect(html(page)).toHaveAttribute('data-org-theme', '');
  expect(await variable(html(page), '--primary-fill')).toBe(ORG_FILL);
}

async function expectViewerTheme(page: Page, id: ThemeId): Promise<void> {
  await expect(html(page)).toHaveAttribute('data-theme', id);
  await expect(html(page)).not.toHaveAttribute('data-org-theme');
  expect(await html(page).evaluate((el) => el.style.length)).toBe(0);
}

function collectErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => {
    if (m.type() === 'error') errors.push(m.text());
  });
  return errors;
}

const abortScripts = (page: Page) =>
  page.route('**/*', (route) =>
    route.request().resourceType() === 'script'
      ? route.abort()
      : route.fallback(),
  );

test.describe('Organization theme (@cicd)', () => {
  let data: OrgThemeData;

  test.beforeEach(async ({ context }) => {
    data = await getOrgThemeData(context);
  });

  test('covers every page of what the organization owns', async ({ page }) => {
    const errors = collectErrors(page);
    const paths = [
      ...Object.values(entityPages(data)),
      `/tournament/${data.event_only_tournament_pk}`,
      `/tournament/${data.tournament_pk}/bracket`,
      `/rollcall/${data.event_pk}`,
    ];
    for (const path of paths) {
      await test.step(path, async () => {
        await openPage(page, path);
        await expectOrgTheme(page);
      });
    }
    expect(errors).toEqual([]);
  });

  test('a dialog, a toast and a popover opened there use it', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.admin_pk);
    // Only the failure matters: it shows a toast over the dialog.
    await page.route('**/api/steam/auto-assign/', (route) =>
      route.fulfill({ status: 500, json: { error: 'stubbed' } }),
    );
    await openPage(page, `/tournament/${data.tournament_pk}/bracket`);

    const docs = page.getByTestId('nav-docs-trigger');
    const popover = page.getByTestId('nav-docs-panel');
    await docs.click();
    await expect(popover).toBeVisible();
    expect(await variable(popover, '--primary-fill')).toBe(ORG_FILL);
    await page.keyboard.press('Escape');
    await expect(popover).toBeHidden();

    await page.getByTestId('auto-assign-btn').click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    expect(await variable(dialog, '--primary-fill')).toBe(ORG_FILL);

    const toast = page
      .locator('[data-sonner-toast]')
      .filter({ hasText: 'Failed to fetch auto-assign preview' });
    await expect(toast).toBeVisible();
    expect(await variable(toast, '--primary-fill')).toBe(ORG_FILL);
  });

  test('leaving restores the viewer theme', async ({ context, page }) => {
    await setThemeCookies(context, { theme: VIEWER });
    await openPage(page, `/tournament/${data.tournament_pk}`);
    await expectOrgTheme(page);
    await page.locator('header a[href="/tournaments"]').first().click();
    await expect(page).toHaveURL(/\/tournaments$/);
    await expectViewerTheme(page, VIEWER);
  });

  test('following a link changes the theme once, with the page', async ({
    page,
  }) => {
    const roots = new Set<string>();
    page.on('request', (request) => {
      if (new URL(request.url()).pathname === '/app/root.tsx')
        roots.add(request.url());
    });
    // The page waits 300 ms for the theme, so answer without the backend's delay.
    const themePath = `/api/organizations/${data.themed_org_pk}/theme/`;
    const body = await (await page.request.get(themePath)).text();
    await page.route(`**${themePath}`, (route) =>
      route.fulfill({ contentType: 'application/json', body }),
    );
    await openPage(page, `/tournaments?organization=${data.themed_org_pk}`);
    await page.getByTestId('tournaments-tab-archived').click();
    const link = page.getByTestId(`tournament-view-${data.tournament_pk}`);
    await expect(link).toBeVisible();
    await expectViewerTheme(page, DEFAULT_THEME_ID);

    const changes = await recordChanges(page, THEMED_CUP);
    await link.click();
    await expect(page.locator('h1')).toHaveText(THEMED_CUP);
    await expectOrgTheme(page);
    expect(
      roots.size,
      'Vite served root.tsx twice after an edit, so loaders fill another query client. Restart frontend and nginx.',
    ).toBeLessThanOrEqual(1);
    expect(await changes()).toEqual([{ theme: ORG_BASE, onPage: true }]);
  });

  test('Back keeps the theme until the page changes', async ({
    context,
    page,
  }) => {
    await setThemeCookies(context, { theme: VIEWER });
    await openPage(page, `/tournament/${data.tournament_pk}`);
    await clientGo(page, `/tournament/${data.plain_tournament_pk}`);
    await expect(page.locator('h1')).toHaveText(PLAIN_CUP);
    await expectViewerTheme(page, VIEWER);

    let release!: () => void;
    const released = new Promise<void>((resolve) => (release = resolve));
    const delay = async (route: Route) => {
      await released;
      await route.continue();
    };
    await page.route(`**/api/tournaments/${data.tournament_pk}/`, delay);
    const changes = await recordChanges(page, THEMED_CUP);
    const requested = page.waitForRequest(
      `**/api/tournaments/${data.tournament_pk}/`,
    );
    await page.evaluate(() => history.back());
    await requested;
    await page.waitForTimeout(1000);
    expect(new URL(page.url()).pathname).toBe(
      `/tournament/${data.tournament_pk}`,
    );
    await expect(page.locator('h1')).toHaveText(PLAIN_CUP);
    await expectViewerTheme(page, VIEWER);
    expect(await changes()).toEqual([]);

    release();
    await expect(page.locator('h1')).toHaveText(THEMED_CUP);
    await expectOrgTheme(page);
    expect(await changes()).toEqual([{ theme: ORG_BASE, onPage: true }]);
  });

  test('a nested theme scope is free of the organization colours', async ({
    page,
  }) => {
    const nested = () =>
      page.evaluate(
        ([base, names]) => {
          const scope = document.body.appendChild(
            document.createElement('div'),
          );
          scope.dataset.theme = base as string;
          scope.className = 'dark';
          const style = getComputedStyle(scope);
          const values = (names as string[]).map((name) => [
            name,
            style.getPropertyValue(name).trim(),
          ]);
          scope.remove();
          return values;
        },
        [ORG_BASE, names] as const,
      );
    await openPage(page, `/tournament/${data.tournament_pk}`);
    const names = await html(page).evaluate((el) => [...el.style]);
    expect(names).toContain('--primary-fill');
    expect(names).toContain('--surface-hue');
    const inside = await nested();
    await openPage(page, '/tournaments');
    expect(inside).toEqual(await nested());
  });

  test('the switch on /themes turns organization themes off and on', async ({
    page,
  }) => {
    const path = `/organizations/${data.themed_org_pk}`;
    const toggle = page.getByRole('switch', {
      name: 'Show organization themes on their pages',
    });
    await openPage(page, '/themes');
    await expect(toggle).toBeChecked();
    await toggle.click();
    await expect(toggle).not.toBeChecked();
    await openPage(page, path);
    await expectViewerTheme(page, DEFAULT_THEME_ID);

    await openPage(page, '/themes');
    await expect(toggle).not.toBeChecked();
    await toggle.click();
    await openPage(page, path);
    await expectOrgTheme(page);
  });
});

/** Records `<html>` theme changes from now on, and whether `text` was on the page by then. */
async function recordChanges(page: Page, text: string) {
  type Change = { theme: string | null; onPage: boolean };
  type ChangeWindow = Window & { __themeChanges?: Change[] };
  await page.evaluate((expected) => {
    const changes: Change[] = [];
    (window as ChangeWindow).__themeChanges = changes;
    const root = document.documentElement;
    let last = root.dataset.theme;
    new MutationObserver(() => {
      if (root.dataset.theme === last) return;
      last = root.dataset.theme;
      changes.push({
        theme: last ?? null,
        onPage:
          document.querySelector('h1')?.textContent?.includes(expected) ??
          false,
      });
    }).observe(root, { attributeFilter: ['data-theme'] });
  }, text);
  return () =>
    page.evaluate(() => (window as ChangeWindow).__themeChanges ?? []);
}

test.describe('Organization theme at first paint (@cicd)', () => {
  const CASES: {
    name: string;
    cookies: Parameters<typeof setThemeCookies>[1];
    theme: ThemeId;
    org: boolean;
    scripts: boolean;
  }[] = [
    {
      name: 'no cookie',
      cookies: {},
      theme: ORG_BASE,
      org: true,
      scripts: true,
    },
    {
      name: 'a viewer theme',
      cookies: { theme: VIEWER },
      theme: ORG_BASE,
      org: true,
      scripts: true,
    },
    {
      name: 'a viewer theme and the opt-out',
      cookies: { theme: VIEWER, orgThemes: 'off' },
      theme: VIEWER,
      org: false,
      scripts: true,
    },
    {
      name: 'the opt-out before any script loads',
      cookies: { theme: VIEWER, orgThemes: 'off' },
      theme: VIEWER,
      org: false,
      scripts: false,
    },
  ];

  for (const { name, cookies, theme, org, scripts } of CASES) {
    test(`shows one theme from the start: ${name}`, async ({
      context,
      page,
    }) => {
      const { themed_org_pk } = await getOrgThemeData(context);
      await setThemeCookies(context, cookies);
      const samples = await recordHtmlTheme(page);
      if (!scripts) await abortScripts(page);
      await page.goto(`/organizations/${themed_org_pk}`);
      if (scripts) {
        await waitForHtmlHydration(page);
        await expect(page.locator('h1')).toHaveText('Theme Showcase Org');
      }
      if (org) await expectOrgTheme(page);
      else await expectViewerTheme(page, theme);

      const primaryFill = await variable(html(page), '--primary-fill');
      const seen = await samples();
      expect(seen.map(({ at }) => at)).toEqual(
        expect.arrayContaining(['body', 'frame']),
      );
      // A production build's stylesheet still loads at `body`, and blocks painting until then.
      const unstyled = (s: HtmlThemeSample) =>
        s.at === 'body' && s.primaryFill === '';
      expect(
        seen.filter(
          (s) =>
            s.theme !== theme ||
            (s.primaryFill !== primaryFill && !unstyled(s)),
        ),
      ).toEqual([]);
    });
  }

  // nginx caches this HTML for everybody, under a key without these cookies.
  test('server HTML never depends on a theme cookie', async ({ context }) => {
    const pages = entityPages(await getOrgThemeData(context));
    for (const path of Object.values(pages)) {
      const plain = await rawHtml(path);
      const tag = /<html[^>]*>/.exec(plain)?.[0] ?? '';
      expect(tag, path).toContain('data-org-theme');
      expect(tag, path).toContain(`data-theme="${ORG_BASE}"`);
      for (const cookie of [
        `df-theme=${VIEWER}`,
        'df-org-themes=off',
        `df-theme=${VIEWER}; df-org-themes=off`,
      ]) {
        expect(
          (await rawHtml(path, cookie)) === plain,
          `${path} with ${cookie}`,
        ).toBe(true);
      }
    }
  });
});

test.describe('Organization theme in the Discord Activity (@cicd)', () => {
  /** The Activity's fixture organization has no theme of its own. */
  const stubTheme = (context: BrowserContext) =>
    context.route('**/api/organizations/*/theme/', (route) =>
      route.fulfill({
        json: {
          organization_pk: Number(
            /organizations\/(\d+)\//.exec(route.request().url())?.[1],
          ),
          theme: {
            base: ORG_BASE,
            primary: '#0f766e',
            accent: null,
            background_tint: null,
            radius: null,
            heading_font: null,
          },
        },
      }),
    );

  test('the header menu turns it off and on', async ({ context, page }) => {
    const setup = await setupDiscordActivity(context);
    await stubTheme(context);
    const activity = await openActivityHarness(page, setup);
    const root = activity.locator('html');
    const item = activity.getByTestId('activity-menu-org-theme');
    const menu = activity.getByTestId('activity-menu-trigger');
    await expect(menu).toBeVisible({ timeout: 30_000 });
    await expect(root).toHaveAttribute('data-theme', ORG_BASE);
    expect(await variable(root, '--primary-fill')).toBe(ORG_FILL);

    await menu.click();
    await expect(item).toBeChecked();
    await item.click();
    await expect(root).toHaveAttribute('data-theme', DEFAULT_THEME_ID);
    await expect(root).not.toHaveAttribute('data-org-theme');

    await menu.click();
    await expect(item).not.toBeChecked();
    await item.click();
    await expect(root).toHaveAttribute('data-theme', ORG_BASE);
  });
});
