import { useSyncExternalStore } from 'react';

import { subscribeThemeInputs, viewerThemeInputs } from './inputs';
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
