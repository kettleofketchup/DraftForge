// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  readOrgThemesAllowed,
  readViewerTheme,
  setOrgThemesAllowed,
  setViewerTheme,
} from '../cookies';
import { subscribeThemeInputs, viewerThemeInputs } from '../inputs';
import { DEFAULT_THEME_ID } from '../registry';
import { VIEWER_ID } from './firstPaintCases';

const YEAR = 60 * 60 * 24 * 365;

function interceptCookie(access: PropertyDescriptor): void {
  Object.defineProperty(document, 'cookie', { configurable: true, ...access });
}

function recordWrites(): string[] {
  const writes: string[] = [];
  interceptCookie({ get: () => '', set: (value) => writes.push(value) });
  return writes;
}

const restoreCookie = () =>
  Reflect.deleteProperty(document, 'cookie') || undefined;

function reset(): void {
  restoreCookie();
  setViewerTheme(null);
  setOrgThemesAllowed(true);
}

beforeEach(reset);
afterEach(() => {
  vi.unstubAllGlobals();
  reset();
});

describe('reading', () => {
  it('reads a registered theme', () => {
    expect(readViewerTheme(`a=1; df-theme=${VIEWER_ID}`)).toBe(VIEWER_ID);
  });

  it.each([
    '',
    'df-theme=',
    'df-theme=no-such-theme',
    'df-theme=InNsYXRlIg%3D%3D',
    `df-theme=${VIEWER_ID.toUpperCase()}`,
    'df-theme=%',
  ])('ignores %j', (header) => {
    expect(readViewerTheme(header)).toBeNull();
  });

  it("turns organization themes off only for 'off'", () => {
    expect(readOrgThemesAllowed('df-org-themes=off')).toBe(false);
    expect(readOrgThemesAllowed('')).toBe(true);
    expect(readOrgThemesAllowed('df-org-themes=0')).toBe(true);
  });
});

describe('writing', () => {
  it('writes the same attributes as df-locale', () => {
    const writes = recordWrites();
    setViewerTheme(VIEWER_ID);
    setOrgThemesAllowed(false);
    expect(writes).toEqual([
      `df-theme=${VIEWER_ID}; Path=/; Max-Age=${YEAR}; SameSite=Lax`,
      `df-org-themes=off; Path=/; Max-Age=${YEAR}; SameSite=Lax`,
    ]);
  });

  it('adds Secure on https', () => {
    vi.stubGlobal('location', { protocol: 'https:' });
    const writes = recordWrites();
    setViewerTheme(VIEWER_ID);
    expect(writes).toEqual([
      `df-theme=${VIEWER_ID}; Path=/; Max-Age=${YEAR}; SameSite=Lax; Secure`,
    ]);
  });

  it("deletes the cookie for 'Site default'", () => {
    setViewerTheme(VIEWER_ID);
    expect(document.cookie).toBe(`df-theme=${VIEWER_ID}`);
    setViewerTheme(null);
    expect(document.cookie).toBe('');
    expect(viewerThemeInputs().viewerTheme).toBeNull();
  });

  it('keeps a theme chosen by name even when it is the default', () => {
    setViewerTheme(DEFAULT_THEME_ID);
    expect(document.cookie).toBe(`df-theme=${DEFAULT_THEME_ID}`);
    expect(readViewerTheme(document.cookie)).toBe(DEFAULT_THEME_ID);
  });

  it('deletes the opt-out when organization themes are allowed again', () => {
    setOrgThemesAllowed(false);
    expect(viewerThemeInputs().orgThemesAllowed).toBe(false);
    setOrgThemesAllowed(true);
    expect(document.cookie).toBe('');
    expect(viewerThemeInputs().orgThemesAllowed).toBe(true);
  });

  it('notifies subscribers until they unsubscribe', () => {
    const onChange = vi.fn();
    const unsubscribe = subscribeThemeInputs(onChange);
    setViewerTheme(VIEWER_ID);
    setOrgThemesAllowed(false);
    expect(onChange).toHaveBeenCalledTimes(2);
    unsubscribe();
    setViewerTheme(null);
    expect(onChange).toHaveBeenCalledTimes(2);
  });

  it('follows a choice made in another tab', () => {
    setViewerTheme(VIEWER_ID);
    document.cookie = 'df-theme=; Path=/; Max-Age=0';
    expect(viewerThemeInputs().viewerTheme).toBeNull();
  });
});

describe('without cookie access', () => {
  const blocked = {
    'throwing cookies': () => {
      const refuse = () => {
        throw new DOMException('blocked', 'SecurityError');
      };
      interceptCookie({ get: refuse, set: refuse });
    },
    'cookies dropped silently': () => {
      interceptCookie({ get: () => '', set: () => undefined });
    },
  };

  it.each(Object.entries(blocked))(
    'keeps choices for this page view with %s',
    (_name, block) => {
      block();
      expect(viewerThemeInputs()).toEqual({
        viewerTheme: null,
        orgThemesAllowed: true,
      });
      expect(() => setViewerTheme(VIEWER_ID)).not.toThrow();
      setOrgThemesAllowed(false);
      expect(viewerThemeInputs()).toEqual({
        viewerTheme: VIEWER_ID,
        orgThemesAllowed: false,
      });
      setViewerTheme(null);
      expect(viewerThemeInputs().viewerTheme).toBeNull();
    },
  );
});

describe('the setting of the Activity', () => {
  const stored = new Map<string, string>();
  beforeEach(() => {
    stored.clear();
    vi.resetModules();
    vi.stubGlobal('localStorage', {
      getItem: (key: string) => stored.get(key) ?? null,
      setItem: (key: string, value: string) => stored.set(key, value),
      removeItem: (key: string) => stored.delete(key),
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it('lasts through a reload', async () => {
    const first = await import('../cookies');
    expect(first.activityOrgThemesAllowed()).toBe(true);
    first.setActivityOrgThemesAllowed(false);
    expect(first.activityOrgThemesAllowed()).toBe(false);

    vi.resetModules();
    const second = await import('../cookies');
    expect(second.activityOrgThemesAllowed()).toBe(false);
    second.setActivityOrgThemesAllowed(true);
    expect(stored.size).toBe(0);
  });

  it('leaves the site cookie alone', async () => {
    const cookies = await import('../cookies');
    cookies.setActivityOrgThemesAllowed(false);
    expect(cookies.readOrgThemesAllowed(document.cookie)).toBe(true);
  });
});
