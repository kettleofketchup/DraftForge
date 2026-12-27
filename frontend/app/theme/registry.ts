export interface ThemeDef {
  id: string;
  name: string;
  description: string;
  /** False when every background is one flat colour. */
  gradient: boolean;
  /** `--base-200`, the lightest surface with coloured text on it. */
  textSurface: readonly [l: number, c: number, h: number];
  /** `--base-300`, the raised card. */
  tintSurface: readonly [l: number, c: number, h: number];
  /** False keeps the theme out of the bases an organization can pick. */
  orgSelectable?: false;
}

/** One entry per file in styles/themes, under the same name. */
export const THEMES = [
  {
    id: 'neon',
    name: 'Neon',
    description: 'Violet and cyan glow on deep slate',
    gradient: true,
    textSurface: [0.35, 0.04, 260],
    tintSurface: [0.32, 0.042, 260],
  },
  {
    id: 'slate',
    name: 'Slate',
    description:
      'Near-black and flat, with hairline borders and a white accent',
    gradient: false,
    textSurface: [0.27, 0, 0],
    tintSurface: [0.25, 0, 0],
  },
  {
    id: 'aegis',
    name: 'Aegis',
    description: 'Burnished copper on warm charcoal, with hard edges',
    gradient: false,
    textSurface: [0.28, 0.014, 50],
    tintSurface: [0.255, 0.013, 50],
  },
  {
    id: 'tidal',
    name: 'Tidal',
    description: 'Deep teal in soft layers, with pale aqua and sand',
    gradient: false,
    textSurface: [0.32, 0.042, 203],
    tintSurface: [0.29, 0.042, 203],
  },
] as const satisfies readonly ThemeDef[];

export type ThemeId = (typeof THEMES)[number]['id'];

export const DEFAULT_THEME_ID: ThemeId = 'neon';

export function isThemeId(value: unknown): value is ThemeId {
  return THEMES.some(({ id }) => id === value);
}

export function themeDef(id: ThemeId): ThemeDef {
  const found = THEMES.find((theme) => theme.id === id);
  if (!found) throw new Error(`unknown theme ${id}`);
  return found;
}
