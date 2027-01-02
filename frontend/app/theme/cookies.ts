import { readRawCookie } from '../lib/cookies';
import { notifyThemeInputs } from './listeners';
import { isThemeId, type ThemeId } from './registry';

export const THEME_COOKIE = 'df-theme';
export const ORG_THEMES_COOKIE = 'df-org-themes';
export const ORG_THEMES_OFF = 'off';

const MAX_AGE = 60 * 60 * 24 * 365;

/** Choices the browser refused to store. They last for this page view. */
const unsaved = new Map<string, string | null>();

// Not decoded: the head script compares the same raw value.
export function readViewerTheme(cookieHeader: string): ThemeId | null {
  const value = readRawCookie(cookieHeader, THEME_COOKIE);
  return isThemeId(value) ? value : null;
}

export function readOrgThemesAllowed(cookieHeader: string): boolean {
  return readRawCookie(cookieHeader, ORG_THEMES_COOKIE) !== ORG_THEMES_OFF;
}

function documentCookies(): string {
  try {
    return document.cookie;
  } catch {
    return '';
  }
}

function write(name: string, value: string | null): void {
  const secure = location.protocol === 'https:' ? '; Secure' : '';
  try {
    document.cookie = `${name}=${value ?? ''}; Path=/; Max-Age=${value === null ? 0 : MAX_AGE}; SameSite=Lax${secure}`;
  } catch {
    // Read back below.
  }
  if ((readRawCookie(documentCookies(), name) ?? null) === value)
    unsaved.delete(name);
  else unsaved.set(name, value);
  notifyThemeInputs();
}

/** This browser's cookies, with the choices it refused to store. */
export function themeCookieHeader(): string {
  const refused = [...unsaved].map(([name, value]) => `${name}=${value ?? ''}`);
  return [...refused, documentCookies()].join('; ');
}

/** `null` is "Site default": the viewer follows later changes of the default. */
export function setViewerTheme(id: ThemeId | null): void {
  write(THEME_COOKIE, id);
}

export function setOrgThemesAllowed(allowed: boolean): void {
  write(ORG_THEMES_COOKIE, allowed ? null : ORG_THEMES_OFF);
}

// --- Discord Activity -------------------------------------------------------

/** The Activity's iframe cannot see the site's cookies, so it keeps its own setting. */
const ACTIVITY_KEY = ORG_THEMES_COOKIE;

let activityAllowed: boolean | null = null;

export function activityOrgThemesAllowed(): boolean {
  if (activityAllowed === null) {
    try {
      activityAllowed = localStorage.getItem(ACTIVITY_KEY) !== ORG_THEMES_OFF;
    } catch {
      activityAllowed = true;
    }
  }
  return activityAllowed;
}

export function setActivityOrgThemesAllowed(allowed: boolean): void {
  activityAllowed = allowed;
  try {
    if (allowed) localStorage.removeItem(ACTIVITY_KEY);
    else localStorage.setItem(ACTIVITY_KEY, ORG_THEMES_OFF);
  } catch {
    // Lasts for this session.
  }
  notifyThemeInputs();
}
