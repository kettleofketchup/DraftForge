// @vitest-environment jsdom
import { describe, expect, it } from 'vitest';

import { readOrgThemesAllowed, readViewerTheme } from '../cookies';
import { themeHeadScript } from '../headScript';
import { DEFAULT_THEME_ID, THEMES } from '../registry';
import { resolveTheme } from '../resolve';
import { FIRST_PAINT_CASES, ORG_THEME, VIEWER_ID } from './firstPaintCases';

const ORG_ATTRIBUTES = `data-theme="${ORG_THEME.base}" data-org-theme="" style="--primary: red"`;
const PLAIN_ATTRIBUTES = `data-theme="${DEFAULT_THEME_ID}"`;

function load(
  attributes: string,
  cookie: PropertyDescriptor,
  script = themeHeadScript(),
): HTMLElement {
  const page = new DOMParser().parseFromString(
    `<!doctype html><html lang="en" class="dark" ${attributes}></html>`,
    'text/html',
  );
  Object.defineProperty(page, 'cookie', cookie);
  new Function('document', script)(page);
  return page.documentElement;
}

describe('themeHeadScript', () => {
  it.each(FIRST_PAINT_CASES)(
    'agrees with resolveTheme: $name',
    ({ cookie, orgHtml, expectedId, orgKept }) => {
      const html = load(orgHtml ? ORG_ATTRIBUTES : PLAIN_ATTRIBUTES, {
        get: () => cookie,
      });
      expect(html.dataset.theme).toBe(expectedId);
      expect(html.hasAttribute('data-org-theme')).toBe(orgKept);
      expect(html.style.getPropertyValue('--primary')).toBe(
        orgKept ? 'red' : '',
      );
      expect(html.className).toBe('dark');

      const resolved = resolveTheme({
        preview: undefined,
        orgTheme: orgHtml ? ORG_THEME : null,
        orgThemesAllowed: readOrgThemesAllowed(cookie),
        viewerTheme: readViewerTheme(cookie),
      });
      expect(resolved.id).toBe(expectedId);
      expect(resolved.source === 'org').toBe(orgKept);
    },
  );

  it('leaves the HTML alone when cookies throw', () => {
    const html = load(ORG_ATTRIBUTES, {
      get: () => {
        throw new Error('blocked');
      },
    });
    expect(html.outerHTML).toContain(ORG_ATTRIBUTES);
  });

  it('takes its themes and fallback from its arguments', () => {
    const script = themeHeadScript(['one', 'two'], 'two');
    const theme = (cookie: string) =>
      load(PLAIN_ATTRIBUTES, { get: () => cookie }, script).dataset.theme;
    expect(theme('df-theme=one')).toBe('one');
    expect(theme(`df-theme=${VIEWER_ID}`)).toBe('two');
  });

  it('holds only registry constants', () => {
    const script = themeHeadScript();
    const ids = JSON.stringify(THEMES.map(({ id }) => id));
    expect(script).toContain(ids);
    expect(script.replace(ids, '[]').replace(`"${DEFAULT_THEME_ID}"`, '')).toBe(
      themeHeadScript([], '').replace('""', ''),
    );
    expect(script).not.toMatch(/[<&]/);
  });
});
