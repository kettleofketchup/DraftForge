import type { Locator, Page } from '@playwright/test';

import { THEME_COOKIE } from '../../../../app/theme/cookies';
import {
  DEFAULT_THEME_ID,
  THEMES,
  type ThemeId,
} from '../../../../app/theme/registry';
import { expect, test } from '../../fixtures';
import {
  rawHtml,
  recordHtmlTheme,
  setThemeCookies,
  waitForHtmlHydration,
} from '../../fixtures/theme';

const html = (page: Page) => page.locator('html');

const OTHER = THEMES.find(({ id }) => id !== DEFAULT_THEME_ID)!;

/** What `property: value` computes to on the page, so expectations follow the theme file. */
const computed = (page: Page, property: string, value: string) =>
  page.evaluate(
    ([name, val]) => {
      const probe = document.body.appendChild(document.createElement('div'));
      probe.style.setProperty(name, val);
      const result = getComputedStyle(probe).getPropertyValue(name);
      probe.remove();
      return result;
    },
    [property, value],
  );

const style = (target: Locator, property: string, pseudo?: string) =>
  target.evaluate(
    (el, [name, part]) =>
      getComputedStyle(el, part).getPropertyValue(name as string),
    [property, pseudo] as const,
  );

async function openPage(page: Page, path: string): Promise<void> {
  await page.goto(path);
  await waitForHtmlHydration(page);
}

/** The panels that use the section radius: a feature card and the call to action. */
const homePanels = (page: Page) => ({
  feature: page
    .locator('.card-edge')
    .filter({ hasText: 'Tournament Brackets' }),
  cta: page.locator('.card-edge[class*="--brand-cta-bg"]'),
});

test.describe('Themes page (@cicd)', () => {
  test('a theme picked there lasts through reload and navigation', async ({
    context,
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(e.message));
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text());
    });
    await openPage(page, '/themes');
    const use = page.getByTestId(`theme-use-${OTHER.id}`);
    await expect(use).toHaveAttribute('aria-pressed', 'false');
    await use.click();
    await expect(html(page)).toHaveAttribute('data-theme', OTHER.id);
    await expect(use).toHaveAttribute('aria-pressed', 'true');

    await page.reload();
    await waitForHtmlHydration(page);
    await expect(html(page)).toHaveAttribute('data-theme', OTHER.id);
    await expect(use).toHaveAttribute('aria-pressed', 'true');

    await page.locator('header a[href="/tournaments"]').first().click();
    await expect(page).toHaveURL(/\/tournaments$/);
    await expect(html(page)).toHaveAttribute('data-theme', OTHER.id);

    await openPage(page, '/themes');
    await page.getByRole('button', { name: 'Use site default' }).click();
    await expect(html(page)).toHaveAttribute('data-theme', DEFAULT_THEME_ID);
    expect(
      (await context.cookies()).filter(({ name }) => name === THEME_COOKIE),
    ).toEqual([]);
    expect(errors).toEqual([]);
  });

  test('the About page links to it', async ({ page }) => {
    await openPage(page, '/about');
    await page.getByRole('link', { name: 'Browse themes' }).click();
    await expect(page).toHaveURL(/\/themes$/);
    await expect(
      page.getByRole('heading', { level: 1, name: 'Themes' }),
    ).toBeVisible();
  });

  test('overlays opened in a specimen use its theme', async ({ page }) => {
    await openPage(page, '/themes');
    await page.getByRole('tab', { name: OTHER.name, exact: true }).click();
    // The tile's compact specimen has the same test id and comes first.
    const specimen = page.getByTestId(`theme-specimen-${OTHER.id}`).last();
    const popover = await specimen.evaluate((el) => {
      const probe = el.appendChild(document.createElement('div'));
      probe.style.background = 'var(--popover)';
      const color = getComputedStyle(probe).backgroundColor;
      probe.remove();
      return color;
    });
    expect(popover).not.toBe(
      await computed(page, 'background-color', 'var(--popover)'),
    );

    await specimen.getByRole('combobox', { name: 'Side' }).click();
    const list = specimen.getByRole('listbox');
    await expect(list).toBeVisible();
    expect(await style(list, 'background-color')).toBe(popover);
    await page.keyboard.press('Escape');

    await specimen.getByRole('button', { name: 'Open dialog' }).click();
    const dialog = specimen.getByRole('dialog');
    await expect(dialog).toBeVisible();
    // Fixed to the viewport, not to the specimen it is mounted in.
    const box = (await dialog.boundingBox())!;
    const { width } = page.viewportSize()!;
    expect(Math.abs(box.x + box.width / 2 - width / 2)).toBeLessThan(16);
  });
});

test.describe('Theme design (@cicd)', () => {
  for (const { id, gradient } of THEMES) {
    test(`shape, type and controls follow the theme: ${id}`, async ({
      context,
      page,
    }) => {
      await setThemeCookies(context, { theme: id });
      await openPage(page, '/themes');
      const specimen = page.getByTestId(`theme-specimen-${id}`).last();

      expect(
        await style(
          specimen.locator('[data-slot=card]'),
          'border-top-left-radius',
        ),
      ).toBe(
        await computed(page, 'border-top-left-radius', 'var(--panel-radius)'),
      );
      expect(
        await style(page.getByRole('heading', { level: 1 }), 'font-weight'),
      ).toBe(await computed(page, 'font-weight', 'var(--heading-weight-bold)'));

      const bodyFont = await computed(page, 'font-family', 'var(--body-font)');
      expect(
        await style(
          specimen.getByRole('button', { name: 'Join' }),
          'font-family',
          '::before',
        ),
      ).toBe(bodyFont);
      await specimen.getByRole('button', { name: 'Show toast' }).click();
      const toast = page.locator('[data-sonner-toast]');
      await expect(toast).toBeVisible();
      expect(await style(toast, 'font-family')).toBe(bodyFont);

      const disabled = specimen.getByRole('button', { name: 'Next' });
      await expect(disabled).toBeDisabled();
      const image = await style(disabled, 'background-image');
      if (gradient) expect(image).toContain('gradient');
      else expect(image).toBe('none');

      const link = specimen.locator('.text-primary', {
        hasText: 'Paper Lanterns',
      });
      expect(await style(link, 'text-decoration-line')).toBe(
        await computed(page, 'text-decoration-line', 'var(--link-cue)'),
      );

      await openPage(page, '/');
      const section = await computed(
        page,
        'border-top-left-radius',
        'var(--section-radius)',
      );
      for (const panel of Object.values(homePanels(page))) {
        expect(await style(panel, 'border-top-left-radius')).toBe(section);
      }
    });
  }

  test('slate underlines a link at rest', async ({ context, page }) => {
    await setThemeCookies(context, { theme: 'slate' });
    await openPage(page, '/themes');
    const link = page
      .getByTestId('theme-specimen-slate')
      .last()
      .locator('.text-primary', { hasText: 'Paper Lanterns' });
    expect(await style(link, 'text-decoration-line')).toBe('underline');
  });

  test('aegis draws its edge on every raised card at rest', async ({
    context,
    page,
  }) => {
    await setThemeCookies(context, { theme: 'aegis' });
    await openPage(page, '/themes');
    const edge = await computed(page, 'box-shadow', 'var(--card-edge)');
    expect(edge).toContain('inset');
    const specimen = page.getByTestId('theme-specimen-aegis').last();
    for (const card of [
      specimen.locator('[data-slot=card]'),
      specimen.locator('.card-3d'),
    ]) {
      expect(await style(card, 'box-shadow')).toContain(edge);
    }
    // No page renders GameCard, so its panel classes are checked on a bare element.
    await page.evaluate(() => {
      const panel = document.body.appendChild(document.createElement('div'));
      panel.dataset.testid = 'game-card-panel';
      panel.className =
        'bg-base-300 shadow-elevated card-edge rounded-section shadow-hover';
    });
    expect(
      await style(page.getByTestId('game-card-panel'), 'box-shadow'),
    ).toContain(edge);

    await openPage(page, '/');
    for (const panel of Object.values(homePanels(page))) {
      expect(await style(panel, 'box-shadow')).toContain(edge);
    }
  });
});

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

  test('a prerendered page paints the viewer theme first', async ({
    context,
    page,
  }) => {
    await setThemeCookies(context, { theme: 'aegis' });
    const samples = await recordHtmlTheme(page);
    await openPage(page, '/');
    const seen = await samples();
    expect(seen.map(({ at }) => at)).toEqual(
      expect.arrayContaining(['body', 'frame']),
    );
    expect(seen.filter(({ theme }) => theme !== 'aegis')).toEqual([]);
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

const THEME_FONTS: Record<ThemeId, string[]> = {
  neon: [],
  slate: ['inter'],
  aegis: ['sofia-sans', 'sofia-sans-extra-condensed'],
  tidal: ['nunito'],
};

test.describe('Theme fonts (@cicd)', () => {
  for (const { id } of THEMES) {
    test(`only the active theme's fonts are requested: ${id}`, async ({
      context,
      page,
    }) => {
      const fonts = new Set<string>();
      page.on('request', (request) => {
        const file = new URL(request.url()).pathname.split('/').pop() ?? '';
        if (file.includes('.woff2'))
          fonts.add(file.replace(/-(latin|cyrillic|greek|vietnamese)\b.*/, ''));
      });
      await setThemeCookies(context, { theme: id });
      await page.goto('/tournaments');
      await waitForHtmlHydration(page);
      await expect(page.locator('h1').first()).toBeVisible();
      await page.evaluate(() => document.fonts.ready);
      await expect.poll(() => [...fonts].sort()).toEqual(THEME_FONTS[id]);
    });
  }
});
