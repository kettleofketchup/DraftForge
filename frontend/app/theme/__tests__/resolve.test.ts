import { describe, expect, it } from 'vitest';

import { DEFAULT_THEME_ID } from '../registry';
import { resolveTheme } from '../resolve';
import { ORG_THEME, VIEWER_ID } from './firstPaintCases';

const none = {
  preview: undefined,
  orgTheme: null,
  orgThemesAllowed: true,
  viewerTheme: null,
};

describe('resolveTheme', () => {
  it('falls back to the site default', () => {
    expect(resolveTheme(none)).toEqual({
      id: DEFAULT_THEME_ID,
      vars: {},
      source: 'default',
    });
  });

  it("uses the viewer's theme over the default", () => {
    expect(resolveTheme({ ...none, viewerTheme: VIEWER_ID })).toMatchObject({
      id: VIEWER_ID,
      source: 'viewer',
    });
  });

  it("uses the organization's theme over the viewer's", () => {
    expect(
      resolveTheme({ ...none, orgTheme: ORG_THEME, viewerTheme: VIEWER_ID }),
    ).toMatchObject({ id: ORG_THEME.base, source: 'org' });
  });

  it("uses the preview over the organization's theme", () => {
    expect(
      resolveTheme({
        ...none,
        preview: { theme: { ...ORG_THEME, base: VIEWER_ID } },
        orgTheme: ORG_THEME,
      }),
    ).toMatchObject({ id: VIEWER_ID, source: 'preview' });
  });

  it('derives variables for the organization and the preview, not the viewer', () => {
    const themed = { ...ORG_THEME, primary: '#0b1f3a' };
    const vars = expect.objectContaining({ '--primary-fill': 'rgb(11 31 58)' });
    expect(resolveTheme({ ...none, orgTheme: themed }).vars).toEqual(vars);
    expect(resolveTheme({ ...none, preview: { theme: themed } }).vars).toEqual(
      vars,
    );
    expect(
      resolveTheme({ ...none, orgTheme: themed, orgThemesAllowed: false }).vars,
    ).toEqual({});
  });

  it("previews 'site default' as the viewer's theme, not the saved one", () => {
    const input = { ...none, preview: { theme: null }, orgTheme: ORG_THEME };
    expect(resolveTheme({ ...input, viewerTheme: VIEWER_ID })).toMatchObject({
      id: VIEWER_ID,
      source: 'viewer',
    });
    expect(resolveTheme(input)).toMatchObject({
      id: DEFAULT_THEME_ID,
      source: 'default',
    });
  });

  it('skips the organization but not the preview for a viewer who opted out', () => {
    const input = {
      ...none,
      orgTheme: ORG_THEME,
      orgThemesAllowed: false,
      viewerTheme: VIEWER_ID,
    };
    expect(resolveTheme(input)).toMatchObject({
      id: VIEWER_ID,
      source: 'viewer',
    });
    expect(
      resolveTheme({ ...input, preview: { theme: ORG_THEME } }),
    ).toMatchObject({ id: ORG_THEME.base, source: 'preview' });
  });
});
