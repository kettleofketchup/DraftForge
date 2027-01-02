type Channels = readonly [l: number, c: number, h: number];

export interface ThemeDef {
  id: string;
  name: string;
  description: string;
  /** False when every background is one flat colour. */
  gradient: boolean;
  /** `--base-200`, the lightest surface with coloured text on it. */
  textSurface: Channels;
  /** `--base-300`, the raised card. */
  tintSurface: Channels;
  /** Tokens of the same names, for what an organization's colour can be mistaken for. */
  colors: Readonly<
    Record<'foreground' | 'success' | 'warning' | 'error', Channels>
  >;
  /** Caps an organization's background tint below MAX_TINT_CHROMA. */
  maxTintChroma?: number;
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
    colors: {
      foreground: [0.968, 0.007, 248],
      success: [0.765, 0.177, 163],
      warning: [0.82, 0.164, 84],
      error: [0.645, 0.246, 16],
    },
    maxTintChroma: 0.01,
  },
  {
    id: 'slate',
    name: 'Slate',
    description:
      'Near-black and flat, with hairline borders and a white accent',
    gradient: false,
    textSurface: [0.27, 0, 0],
    tintSurface: [0.25, 0, 0],
    colors: {
      foreground: [0.985, 0, 0],
      success: [0.77, 0.16, 155],
      warning: [0.82, 0.15, 80],
      error: [0.74, 0.16, 22],
    },
  },
  {
    id: 'aegis',
    name: 'Aegis',
    description: 'Burnished copper on warm charcoal, with hard edges',
    gradient: false,
    textSurface: [0.28, 0.014, 50],
    tintSurface: [0.255, 0.013, 50],
    colors: {
      foreground: [0.945, 0.012, 75],
      success: [0.78, 0.14, 148],
      warning: [0.88, 0.16, 100],
      error: [0.749, 0.162, 15],
    },
  },
  {
    id: 'tidal',
    name: 'Tidal',
    description: 'Deep teal in soft layers, with pale aqua and sand',
    gradient: false,
    textSurface: [0.32, 0.042, 203],
    tintSurface: [0.29, 0.042, 203],
    colors: {
      foreground: [0.965, 0.012, 190],
      success: [0.8, 0.17, 148],
      warning: [0.865, 0.155, 92],
      error: [0.8, 0.123, 20],
    },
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
