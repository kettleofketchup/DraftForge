import { buildOrgThemeVars } from './orgTheme';
import { DEFAULT_THEME_ID, type ThemeId } from './registry';
import type { OrgThemeConfig, ResolvedTheme, ThemePreview } from './types';

/** The one place that decides which theme a page shows. `headScript.ts` mirrors it for the first paint. */
export function resolveTheme({
  preview,
  orgTheme,
  orgThemesAllowed,
  viewerTheme,
}: {
  preview: ThemePreview | undefined;
  orgTheme: OrgThemeConfig | null;
  orgThemesAllowed: boolean;
  viewerTheme: ThemeId | null;
}): ResolvedTheme {
  const applied = (
    theme: OrgThemeConfig,
    source: 'preview' | 'org',
  ): ResolvedTheme => ({
    id: theme.base,
    vars: buildOrgThemeVars(theme),
    source,
  });
  if (preview?.theme) return applied(preview.theme, 'preview');
  if (!preview && orgTheme && orgThemesAllowed) return applied(orgTheme, 'org');
  if (viewerTheme) return { id: viewerTheme, vars: {}, source: 'viewer' };
  return { id: DEFAULT_THEME_ID, vars: {}, source: 'default' };
}
