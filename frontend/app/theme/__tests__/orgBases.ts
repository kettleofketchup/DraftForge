import { themeDef, type ThemeId, THEMES } from '../registry';
import type { OrgThemeConfig } from '../types';

export type OrgBase = OrgThemeConfig['base'];

const isOrgBase = (id: ThemeId): id is OrgBase =>
  themeDef(id).orgSelectable !== false;

export const ORG_BASES: readonly OrgBase[] = THEMES.map(({ id }) => id).filter(
  isOrgBase,
);
