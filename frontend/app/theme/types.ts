import type { ThemeId } from './registry';

export interface OrgThemeConfig {
  base: ThemeId;
  primary: string | null;
  accent: string | null;
  background_tint: string | null;
  radius: string | null;
  heading_font: string | null;
}

export type ThemeVars = Record<`--${string}`, string>;

/** `theme: null` previews "Site default". */
export type ThemePreview = { theme: OrgThemeConfig | null };

export interface ResolvedTheme {
  id: ThemeId;
  vars: ThemeVars;
  source: 'preview' | 'org' | 'viewer' | 'default';
}
