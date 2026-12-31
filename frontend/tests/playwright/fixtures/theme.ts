import {
  request,
  type APIRequestContext,
  type BrowserContext,
  type Page,
} from '@playwright/test';

import { ORG_THEMES_COOKIE, THEME_COOKIE } from '../../../app/theme/cookies';
import type { ThemeId } from '../../../app/theme/registry';
import { BASE_URL } from './base-url';

export interface HtmlThemeSample {
  /** `frame` is what the first paint shows; `change` is any later write to `<html>`. */
  at: 'body' | 'frame' | 'change';
  theme: string | null;
  primaryFill: string;
}

type RecorderWindow = Window & { __htmlThemeSamples?: HtmlThemeSample[] };

/** Records the theme on `<html>` from the moment `<body>` exists. Call before navigating. */
export async function recordHtmlTheme(
  page: Page,
): Promise<() => Promise<HtmlThemeSample[]>> {
  await page.addInitScript(() => {
    const samples: HtmlThemeSample[] = [];
    (window as RecorderWindow).__htmlThemeSamples = samples;
    const sample = (at: HtmlThemeSample['at']) => {
      const html = document.documentElement;
      samples.push({
        at,
        theme: html.getAttribute('data-theme'),
        primaryFill: getComputedStyle(html)
          .getPropertyValue('--primary-fill')
          .trim(),
      });
    };
    let started = false;
    new MutationObserver((records) => {
      if (!started) {
        if (!document.body) return;
        started = true;
        sample('body');
        requestAnimationFrame(() => sample('frame'));
      } else if (
        records.some(
          ({ type, target }) =>
            type === 'attributes' && target === document.documentElement,
        )
      ) {
        sample('change');
      }
    }).observe(document, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['data-theme', 'style'],
    });
  });
  return () =>
    page.evaluate(() => (window as RecorderWindow).__htmlThemeSamples ?? []);
}

/** React has hydrated the document, so it owns the attributes on `<html>`. */
export async function waitForHtmlHydration(page: Page): Promise<void> {
  await page.waitForFunction(() =>
    Object.keys(document.documentElement).some((key) =>
      key.startsWith('__reactFiber$'),
    ),
  );
  // The re-render with the browser's own inputs follows the hydrating commit.
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
      ),
  );
}

export async function setThemeCookies(
  context: BrowserContext,
  { theme, orgThemes }: { theme?: ThemeId | (string & {}); orgThemes?: 'off' },
): Promise<void> {
  const cookies = [
    { name: THEME_COOKIE, value: theme },
    { name: ORG_THEMES_COOKIE, value: orgThemes },
  ].flatMap(({ name, value }) =>
    value === undefined ? [] : [{ name, value, url: BASE_URL }],
  );
  await context.addCookies(cookies);
}

/** The server's HTML for `path`, from a client that shares nothing with other calls. */
export async function rawHtml(path: string, cookie?: string): Promise<string> {
  const client: APIRequestContext = await request.newContext({
    baseURL: BASE_URL,
    ignoreHTTPSErrors: true,
    extraHTTPHeaders: cookie ? { cookie } : {},
  });
  try {
    const response = await client.get(path);
    if (!response.ok()) throw new Error(`${path}: HTTP ${response.status()}`);
    return await response.text();
  } finally {
    await client.dispose();
  }
}
