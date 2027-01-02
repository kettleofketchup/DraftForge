import type { OrgThemeConfig } from '~/features/org-theme/api.generated';

import type { ThemeId } from './registry';

export type { OrgThemeConfig };

export type ThemeVars = Record<`--${string}`, string>;

/** `theme: null` previews "Site default". */
export type ThemePreview = { theme: OrgThemeConfig | null };

export interface ResolvedTheme {
  id: ThemeId;
  vars: ThemeVars;
  source: 'preview' | 'org' | 'viewer' | 'default';
}
