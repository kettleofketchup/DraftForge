/**
 * The Appearance section of the organization settings. Only the editor
 * organization is changed, and every test starts from its seeded theme.
 */

import type { Browser, Page } from '@playwright/test';

import { DEFAULT_THEME_ID, type ThemeId } from '../../../../app/theme/registry';
import { expect, loginAsUser, test } from '../../fixtures';
import { BASE_URL } from '../../fixtures/base-url';
import {
  resetEditorOrgTheme,
  type OrgThemeData,
} from '../../fixtures/org-theme';
import { waitForHtmlHydration } from '../../fixtures/theme';

/** EDITOR_THEME in backend/tests/data/org_theme.py. */
const SEEDED: ThemeId = 'tidal';
const FILL = 'rgb(194 65 12)';

test.describe.configure({ mode: 'serial' });

async function openPage(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await waitForHtmlHydration(page);
}

async function openEditor(page: Page, orgPk: number): Promise<void> {
  await openPage(page, `/organizations/${orgPk}?settings=appearance`);
  await expect(page.getByTestId(`appearance-base-${SEEDED}`)).toBeChecked();
}

const primaryFill = (page: Page, selector: string) =>
  page
    .locator(selector)
    .evaluate((el) =>
      getComputedStyle(el).getPropertyValue('--primary-fill').trim(),
    );

const panel = '[data-testid="appearance-preview"]';

async function expectPageTheme(
  page: Page,
  id: ThemeId,
  fromOrg = true,
): Promise<void> {
  const html = page.locator('html');
  await expect(html).toHaveAttribute('data-theme', id);
  if (fromOrg) await expect(html).toHaveAttribute('data-org-theme', '');
  else await expect(html).not.toHaveAttribute('data-org-theme');
}

async function saveTheme(page: Page, method: 'PUT' | 'DELETE'): Promise<void> {
  const saved = page.waitForResponse(
    (response) =>
      response.url().endsWith('/theme/') &&
      response.request().method() === method,
  );
  await page.getByTestId('org-settings-save').click();
  expect((await saved).status()).toBe(200);
  await expect(page.getByTestId('org-settings-save-bar')).toHaveCount(0);
}

/** A visitor with nothing of the admin's browser. */
async function asVisitor(
  browser: Browser,
  path: string,
  look: (page: Page) => Promise<void>,
): Promise<void> {
  const context = await browser.newContext({
    baseURL: BASE_URL,
    ignoreHTTPSErrors: true,
    storageState: undefined,
  });
  try {
    const page = await context.newPage();
    await openPage(page, path);
    await look(page);
  } finally {
    await context.close();
  }
}

test.describe('Organization theme editor (@cicd)', () => {
  let data: OrgThemeData;

  test.beforeEach(async ({ context }) => {
    data = await resetEditorOrgTheme(context);
  });

  test('previews in the panel, then on the page, and discards', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.admin_pk);
    await openEditor(page, data.editor_org_pk);
    await expectPageTheme(page, SEEDED);

    await page.getByTestId('appearance-base-aegis').click();
    await page.getByTestId('appearance-primary').fill('C2410C');
    await expect(page.locator(panel)).toHaveAttribute('data-theme', 'aegis');
    await expect.poll(() => primaryFill(page, panel)).toBe(FILL);
    await expectPageTheme(page, SEEDED);

    const onPage = page.getByTestId('appearance-page-preview');
    await onPage.click();
    await expectPageTheme(page, 'aegis', false);
    expect(await primaryFill(page, 'html')).toBe(FILL);

    // "Site default" over a saved theme.
    await page.getByTestId('appearance-base-default').click();
    await expectPageTheme(page, DEFAULT_THEME_ID, false);

    await page.getByTestId('org-settings-discard').click();
    await expect(page.getByTestId(`appearance-base-${SEEDED}`)).toBeChecked();
    await expect(onPage).not.toBeChecked();
    await expectPageTheme(page, SEEDED);
  });

  test('a saved theme shows at once here and to a visitor, and can be reset', async ({
    browser,
    context,
    page,
  }) => {
    const path = `/organizations/${data.editor_org_pk}`;
    await loginAsUser(context, data.admin_pk);
    await openEditor(page, data.editor_org_pk);
    await page.evaluate(() => {
      (window as Window & { __sameDocument?: true }).__sameDocument = true;
    });

    await page.getByTestId('appearance-base-aegis').click();
    await page.getByTestId('appearance-primary').fill('#c2410c');
    await saveTheme(page, 'PUT');
    await expectPageTheme(page, 'aegis');
    expect(await primaryFill(page, 'html')).toBe(FILL);
    expect(
      await page.evaluate(
        () => (window as Window & { __sameDocument?: true }).__sameDocument,
      ),
    ).toBe(true);

    await asVisitor(browser, path, async (visitor) => {
      await expectPageTheme(visitor, 'aegis');
      await visitor.reload();
      await waitForHtmlHydration(visitor);
      await expectPageTheme(visitor, 'aegis');
      expect(await primaryFill(visitor, 'html')).toBe(FILL);
    });

    await page.getByTestId('appearance-reset').click();
    await expectPageTheme(page, 'aegis');
    await saveTheme(page, 'DELETE');
    await expectPageTheme(page, DEFAULT_THEME_ID, false);
    await asVisitor(browser, path, (visitor) =>
      expectPageTheme(visitor, DEFAULT_THEME_ID, false),
    );
  });

  test('organization staff do not see the section', async ({
    context,
    page,
  }) => {
    await loginAsUser(context, data.staff_pk);
    await openPage(
      page,
      `/organizations/${data.editor_org_pk}?settings=appearance`,
    );
    await expect(
      page.getByRole('tabpanel', { name: 'Leagues', exact: true }),
    ).toBeVisible();
    await expect(page).not.toHaveURL(/settings=/);
    await expect(page.getByTestId('org-settings-appearance')).toHaveCount(0);
  });
});
