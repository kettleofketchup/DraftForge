import { useSyncExternalStore } from 'react';

import { activityOrgThemesAllowed } from './cookies';
import {
  subscribeThemeInputs,
  themePreview,
  viewerThemeInputs,
} from './inputs';
import type { ThemeId } from './registry';

export const SITE_DEFAULT = 'site-default';

/** This browser's choice; null on the server and while hydrating, where the cookie is unknown. */
export type ViewerThemeChoice = ThemeId | typeof SITE_DEFAULT | null;

export function useViewerTheme(): ViewerThemeChoice {
  return useSyncExternalStore<ViewerThemeChoice>(
    subscribeThemeInputs,
    () => viewerThemeInputs().viewerTheme ?? SITE_DEFAULT,
    () => null,
  );
}

const allowed = () => true;

/** Whether this browser shows organization themes; true on the server and while hydrating. */
export const useOrgThemesAllowed = (): boolean =>
  useSyncExternalStore(
    subscribeThemeInputs,
    () => viewerThemeInputs().orgThemesAllowed,
    allowed,
  );

export const useActivityOrgThemesAllowed = (): boolean =>
  useSyncExternalStore(subscribeThemeInputs, activityOrgThemesAllowed, allowed);

/** Whether the theme editor's draft restyles the page now. */
export const useThemePreviewed = (): boolean =>
  useSyncExternalStore(
    subscribeThemeInputs,
    () => themePreview() !== undefined,
    () => false,
  );
