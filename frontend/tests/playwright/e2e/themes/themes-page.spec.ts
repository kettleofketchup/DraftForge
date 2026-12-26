import type { Page } from '@playwright/test';

import { DEFAULT_THEME_ID } from '../../../../app/theme/registry';
import { expect, test } from '../../fixtures';
import {
  rawHtml,
  recordHtmlTheme,
  setThemeCookies,
  waitForHtmlHydration,
} from '../../fixtures/theme';

const html = (page: Page) => page.locator('html');

test.describe('Viewer theme (@cicd)', () => {
  test('the viewer theme is applied before first paint and survives hydration', async ({
    context,
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text());
    });
    await setThemeCookies(context, { theme: 'slate' });
    const samples = await recordHtmlTheme(page);

    await page.goto('/tournaments');
    await waitForHtmlHydration(page);

    const seen = await samples();
    expect(seen.map(({ at }) => at)).toEqual(
      expect.arrayContaining(['body', 'frame']),
    );
    expect(seen.filter(({ theme }) => theme !== 'slate')).toEqual([]);
    await expect(html(page)).toHaveAttribute('data-theme', 'slate');
    expect(errors).toEqual([]);
  });

  test('the viewer theme does not depend on hydration', async ({
    context,
    page,
  }) => {
    await setThemeCookies(context, { theme: 'slate' });
    await page.route('**/*', (route) =>
      route.request().resourceType() === 'script'
        ? route.abort()
        : route.fallback(),
    );
    await page.goto('/tournaments');
    await expect(html(page)).toHaveAttribute('data-theme', 'slate');
  });

  test('the viewer theme survives reload, navigation and prerendered pages', async ({
    context,
    page,
  }) => {
    await setThemeCookies(context, { theme: 'slate' });
    await page.goto('/tournaments');
    await page.reload();
    await waitForHtmlHydration(page);
    await expect(html(page)).toHaveAttribute('data-theme', 'slate');

    await page.locator('header a[href="/about"]').first().click();
    await expect(page).toHaveURL(/\/about$/);
    await expect(html(page)).toHaveAttribute('data-theme', 'slate');

    const samples = await recordHtmlTheme(page);
    await page.goto('/');
    await waitForHtmlHydration(page);
    const seen = await samples();
    expect(seen.length).toBeGreaterThanOrEqual(2);
    expect(seen.filter(({ theme }) => theme !== 'slate')).toEqual([]);
  });

  test('an unknown theme cookie shows the default', async ({
    context,
    page,
  }) => {
    await setThemeCookies(context, { theme: 'no-such-theme' });
    await page.goto('/tournaments');
    await waitForHtmlHydration(page);
    await expect(html(page)).toHaveAttribute('data-theme', DEFAULT_THEME_ID);
  });

  test('server HTML does not vary by theme cookie', async () => {
    for (const path of ['/', '/about', '/tournaments']) {
      const plain = await rawHtml(path);
      expect(plain).toContain(`data-theme="${DEFAULT_THEME_ID}"`);
      for (const cookie of [
        'df-theme=slate',
        'df-org-themes=off',
        'df-theme=slate; df-org-themes=off',
      ]) {
        expect(
          (await rawHtml(path, cookie)) === plain,
          `${path} with ${cookie}`,
        ).toBe(true);
      }
    }
  });
});
