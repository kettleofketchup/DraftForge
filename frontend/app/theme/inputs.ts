import {
  readOrgThemesAllowed,
  readViewerTheme,
  themeCookieHeader,
} from './cookies';
import type { ThemeId } from './registry';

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
