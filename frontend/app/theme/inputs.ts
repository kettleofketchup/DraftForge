import {
  readOrgThemesAllowed,
  readViewerTheme,
  themeCookieHeader,
} from './cookies';
import { notifyThemeInputs } from './listeners';
import { HOLD_MS } from './pageOrgTheme';
import type { ThemeId } from './registry';
import type { OrgThemeConfig, ThemePreview } from './types';

export { notifyThemeInputs, subscribeThemeInputs } from './listeners';

export interface ViewerThemeInputs {
  viewerTheme: ThemeId | null;
  orgThemesAllowed: boolean;
}

export function viewerThemeInputs(): ViewerThemeInputs {
  const cookies = themeCookieHeader();
  return {
    viewerTheme: readViewerTheme(cookies),
    orgThemesAllowed: readOrgThemesAllowed(cookies),
  };
}

// --- Editor preview ---------------------------------------------------------

let preview: ThemePreview | undefined;

export const themePreview = (): ThemePreview | undefined => preview;

/** Restyles the site in this browser only, until it is cleared or the route changes. */
export function setThemePreview(next: ThemePreview | undefined): void {
  if (preview === next) return;
  preview = next;
  notifyThemeInputs();
}

// --- Held theme -------------------------------------------------------------

let held: OrgThemeConfig | null = null;

/** The organization theme last committed to `<html>`. */
export const heldOrgTheme = (): OrgThemeConfig | null => held;

export function recordOrgTheme(theme: OrgThemeConfig | null): void {
  held = theme;
}

interface Hold {
  page: string;
  orgId: number | null;
  expired: boolean;
  timer: ReturnType<typeof setTimeout>;
}

let hold: Hold | null = null;

const sameOrg = (a: number | null, b: number | null) =>
  a === null || b === null || a === b;

export const holdExpired = (page: string, orgId: number | null): boolean =>
  hold?.page === page && hold.expired && sameOrg(hold.orgId, orgId);

function endHold(): void {
  if (hold) clearTimeout(hold.timer);
  hold = null;
}

/** Called for each committed page state; `waiting` while its theme is unknown. */
export function trackHold(
  page: string,
  orgId: number | null,
  waiting: boolean,
): void {
  if (hold && (hold.page !== page || !sameOrg(hold.orgId, orgId))) endHold();
  if (hold) {
    hold.orgId ??= orgId;
    return;
  }
  if (!waiting) return;
  const started: Hold = {
    page,
    orgId,
    expired: false,
    timer: setTimeout(() => {
      started.expired = true;
      notifyThemeInputs();
    }, HOLD_MS),
  };
  hold = started;
}

/** A full page load starts without a held theme; tests need the same. */
export function resetHeldTheme(): void {
  endHold();
  held = null;
}
