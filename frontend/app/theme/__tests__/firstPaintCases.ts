import { DEFAULT_THEME_ID, THEMES, type ThemeId } from '../registry';
import type { OrgThemeConfig } from '../types';
import { ORG_BASES } from './orgBases';

function otherTheme(): ThemeId {
  const found = THEMES.find(({ id }) => id !== DEFAULT_THEME_ID);
  if (!found) throw new Error('needs a second theme');
  return found.id;
}

export const VIEWER_ID = otherTheme();

function orgBase(): (typeof ORG_BASES)[number] {
  const found = ORG_BASES.find((id) => id !== VIEWER_ID);
  if (!found) throw new Error('needs an organization theme');
  return found;
}

/** Its base differs from VIEWER_ID, so a case shows which of the two won. */
export const ORG_THEME: OrgThemeConfig = {
  base: orgBase(),
  primary: null,
  accent: null,
  background_tint: null,
  radius: null,
  heading_font: null,
};

export interface FirstPaintCase {
  name: string;
  cookie: string;
  /** The server rendered ORG_THEME into the page. */
  orgHtml: boolean;
  expectedId: ThemeId;
  orgKept: boolean;
}

export const FIRST_PAINT_CASES: readonly FirstPaintCase[] = [
  {
    name: 'no cookie',
    cookie: '',
    orgHtml: false,
    expectedId: DEFAULT_THEME_ID,
    orgKept: false,
  },
  {
    name: 'known theme',
    cookie: `sessionid=abc; df-theme=${VIEWER_ID}; df-locale=es`,
    orgHtml: false,
    expectedId: VIEWER_ID,
    orgKept: false,
  },
  {
    name: 'the default, chosen by name',
    cookie: `df-theme=${DEFAULT_THEME_ID}`,
    orgHtml: false,
    expectedId: DEFAULT_THEME_ID,
    orgKept: false,
  },
  {
    name: 'unknown theme',
    cookie: 'df-theme=no-such-theme',
    orgHtml: false,
    expectedId: DEFAULT_THEME_ID,
    orgKept: false,
  },
  {
    name: 'empty theme',
    cookie: 'df-theme=; df-locale=es',
    orgHtml: false,
    expectedId: DEFAULT_THEME_ID,
    orgKept: false,
  },
  {
    name: 'encoded theme',
    cookie: `df-theme=%${VIEWER_ID.charCodeAt(0).toString(16)}${VIEWER_ID.slice(1)}`,
    orgHtml: false,
    expectedId: DEFAULT_THEME_ID,
    orgKept: false,
  },
  {
    name: 'a cookie whose name only ends the same',
    cookie: `x-df-theme=${VIEWER_ID}; my df-theme=${VIEWER_ID}`,
    orgHtml: false,
    expectedId: DEFAULT_THEME_ID,
    orgKept: false,
  },
  {
    name: 'opt-out without an organization',
    cookie: `df-theme=${VIEWER_ID}; df-org-themes=off`,
    orgHtml: false,
    expectedId: VIEWER_ID,
    orgKept: false,
  },
  {
    name: 'organization page',
    cookie: '',
    orgHtml: true,
    expectedId: ORG_THEME.base,
    orgKept: true,
  },
  {
    name: 'organization page and viewer theme',
    cookie: `df-theme=${VIEWER_ID}`,
    orgHtml: true,
    expectedId: ORG_THEME.base,
    orgKept: true,
  },
  {
    name: 'organization page with an unknown opt-out value',
    cookie: `df-org-themes=offline; df-theme=${VIEWER_ID}`,
    orgHtml: true,
    expectedId: ORG_THEME.base,
    orgKept: true,
  },
  {
    name: 'organization page and opt-out',
    cookie: 'df-org-themes=off',
    orgHtml: true,
    expectedId: DEFAULT_THEME_ID,
    orgKept: false,
  },
  {
    name: 'organization page, opt-out and viewer theme',
    cookie: `df-org-themes=off; df-theme=${VIEWER_ID}`,
    orgHtml: true,
    expectedId: VIEWER_ID,
    orgKept: false,
  },
];
