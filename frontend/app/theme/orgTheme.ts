import { OrgThemeConfigSchema } from '~/features/org-theme/api.generated';
import { getLogger } from '~/lib/logger';

import {
  blend,
  contrast,
  formatRgb,
  oklabDistance,
  type Oklch,
  oklchToRgbClipped,
  oklchToRgbMapped,
  parseHex,
  quantize,
  type Rgb,
  rgbToOklch,
} from './color';
import { MAX_TINT_CHROMA, MIN_DISTANCE } from './limits';
import { themeDef, type ThemeDef } from './registry';
import type { OrgThemeConfig, ThemeVars } from './types';

const log = getLogger('orgTheme');

/** Everything `buildOrgThemeVars` can set. */
export const ORG_VARIABLES = [
  '--primary',
  '--primary-hover',
  '--primary-foreground',
  '--primary-fill',
  '--primary-fill-end',
  '--primary-fill-foreground',
  '--primary-fill-muted',
  '--primary-fill-border',
  '--primary-fill-hover',
  '--primary-fill-hover-end',
  '--primary-fill-hover-filter',
  '--primary-fill-inset',
  '--primary-fill-inset-hover',
  '--ring',
  '--focus-halo',
  '--link-cue',
  '--control-hover-base',
  '--label-shadow',
  '--label-shadow-soft',
  '--icon-shadow',
  '--icon-shadow-soft',

  '--interactive',
  '--accent-ink',
  '--secondary-ink',
  '--secondary-ink-hover',
  '--accent',
  '--accent-foreground',
  '--secondary',
  '--secondary-foreground',
  '--selection',
  '--selection-foreground',
  '--accent-fill',
  '--accent-fill-hover',
  '--interactive-fill',
  '--selection-fill',
  '--chart-2',

  '--surface-hue',
  '--surface-chroma',

  '--radius',
  '--control-radius',
  '--panel-radius',
  '--card-radius',
  '--section-radius',
  '--button-radius',

  '--heading-font',
  '--heading-weight-medium',
  '--heading-weight-semibold',
  '--heading-weight-bold',
  '--heading-tracking',
  '--heading-tracking-tight',
  '--heading-size-adjust',
] as const;

type OrgVariable = (typeof ORG_VARIABLES)[number];
type OrgVars = Partial<Record<OrgVariable, string>>;

/** The theme to use, or null. An unusable one never breaks the page: `Layout` also wraps the error page. */
export function parseOrgTheme(raw: unknown): OrgThemeConfig | null {
  if (raw === null || raw === undefined) return null;
  const parsed = OrgThemeConfigSchema.safeParse(raw);
  if (parsed.success) return parsed.data;
  log.warn('org_theme_unusable', {
    fields: parsed.error.issues.map(({ path }) => path.join('.')),
  });
  return null;
}

// --- Colour -----------------------------------------------------------------

const TEXT_CONTRAST = 4.5;
const EDGE_CONTRAST = 3;
/** More than MIN_STATE_CONTRAST, which is only just visible. */
const HOVER_CONTRAST = 1.2;
/** Opacity of a badge in the colour of its own text. */
const OWN_TINT = 0.2;

const WHITE: Rgb = [1, 1, 1];
const BLACK: Rgb = [0, 0, 0];
const NEAR_BLACK = parseHex('#0f0f0f');

type Surfaces = { text: Rgb; raised: Rgb };

const solid = (color: Oklch): Rgb => quantize(oklchToRgbMapped(color));

function backgroundTint({ base, background_tint }: OrgThemeConfig) {
  if (!background_tint) return null;
  const { c, h } = rgbToOklch(parseHex(background_tint));
  const most = themeDef(base).maxTintChroma ?? MAX_TINT_CHROMA;
  return { c: +Math.min(c, most).toFixed(4), h: +h.toFixed(1) };
}

function surfacesOf(config: OrgThemeConfig): Surfaces {
  const { textSurface, tintSurface } = themeDef(config.base);
  const tint = backgroundTint(config);
  const paint = ([l, c, h]: ThemeDef['textSurface']) =>
    oklchToRgbClipped({ l, c, h, ...tint });
  return { text: paint(textSurface), raised: paint(tintSurface) };
}

/** `from`, or the nearest lightness towards `end` that passes. `end` itself must pass. */
function shift(from: Rgb, end: 0 | 1, passes: (color: Rgb) => boolean): Rgb {
  if (passes(from)) return from;
  const { l, c, h } = rgbToOklch(from);
  let failing = l;
  let passing: number = end;
  let found = end ? WHITE : BLACK;
  for (let i = 0; i < 10; i++) {
    const middle = (failing + passing) / 2;
    const color = solid({ l: middle, c, h });
    if (passes(color)) {
      passing = middle;
      found = color;
    } else failing = middle;
  }
  return found;
}

/** Lightened until it reads on every surface that carries coloured text, and on its own tint. */
const asText = (color: Rgb, { text, raised }: Surfaces): Rgb =>
  shift(
    color,
    1,
    (c) =>
      contrast(c, text) >= TEXT_CONTRAST &&
      contrast(c, blend(c, OWN_TINT, raised)) >= TEXT_CONTRAST,
  );

function lighter(color: Rgb): Rgb {
  const { l, c, h } = rgbToOklch(color);
  return solid({ l: Math.min(1, l + 0.05), c, h });
}

/** Away from the label, so that its contrast grows; towards it when there is no room. */
function hovered(fill: Rgb, darkLabel: boolean): Rgb {
  const differs = (color: Rgb) => contrast(color, fill) >= HOVER_CONTRAST;
  const away = darkLabel ? 1 : 0;
  const room = differs(away ? WHITE : BLACK);
  return shift(fill, room ? away : away ? 0 : 1, differs);
}

function mainFill(
  { base, accent }: OrgThemeConfig,
  fill: Rgb,
  { text }: Surfaces,
) {
  let wantedEnd = fill;
  if (themeDef(base).gradient) {
    const { l, c, h } = rgbToOklch(fill);
    wantedEnd = accent ? parseHex(accent) : solid({ l, c, h: (h + 30) % 360 });
  }

  // Black or white always reads on the chosen colour, so only the end can move.
  const [label] = [WHITE, BLACK]
    .filter((ink) => contrast(ink, fill) >= TEXT_CONTRAST)
    .sort((a, b) => contrast(b, wantedEnd) - contrast(a, wantedEnd));
  const darkLabel = label === BLACK;
  const end = shift(
    wantedEnd,
    darkLabel ? 1 : 0,
    (c) => contrast(label, c) >= TEXT_CONTRAST,
  );
  const ends = [fill, end];
  const states = [...ends, ...ends.map((c) => hovered(c, darkLabel))];
  const reads = (ink: Rgb) =>
    states.every((c) => contrast(ink, c) >= TEXT_CONTRAST);

  const ink = darkLabel && reads(NEAR_BLACK) ? NEAR_BLACK : label;
  const muted = [0.35, 0.25, 0.15, 0.08]
    .map((share) => quantize(blend(fill, share, ink)))
    .find(reads);
  return {
    end,
    endMoved: end !== wantedEnd,
    hover: states[2],
    hoverEnd: states[3],
    label: ink,
    muted: muted ?? ink,
    darkLabel,
    outlined: ends.some((c) => contrast(c, text) < EDGE_CONTRAST),
  };
}

/** A fill for white labels: never so dark that it is lost on a card. */
function colouredFill(accent: Rgb): Rgb {
  const { l, c, h } = rgbToOklch(accent);
  return shift(
    l < 0.42 ? solid({ l: 0.42, c, h }) : accent,
    0,
    (color) => contrast(WHITE, color) >= TEXT_CONTRAST,
  );
}

const ABSENT_SHADOW = '0 0 0 transparent';

const looksAlike = (a: Rgb, b: Rgb) => oklabDistance(a, b) < MIN_DISTANCE;

const themeColor = (
  { base }: OrgThemeConfig,
  name: keyof ThemeDef['colors'],
): Rgb => {
  const [l, c, h] = themeDef(base).colors[name];
  return oklchToRgbClipped({ l, c, h });
};

function primaryVars(config: OrgThemeConfig, fill: Rgb): OrgVars {
  const surfaces = surfacesOf(config);
  const text = asText(fill, surfaces);
  const { c, h } = rgbToOklch(fill);
  const main = mainFill(config, fill, surfaces);
  return {
    '--primary': formatRgb(text),
    '--primary-hover': formatRgb(lighter(text)),
    '--primary-foreground': formatRgb(
      solid({ l: 0.17, c: Math.min(c, 0.03), h }),
    ),
    '--ring': 'var(--primary)',
    '--focus-halo': 'color-mix(in oklab, var(--ring) 70%, transparent)',
    '--link-cue': looksAlike(text, themeColor(config, 'foreground'))
      ? 'underline'
      : 'none',
    '--primary-fill': formatRgb(fill),
    '--primary-fill-end': formatRgb(main.end),
    '--primary-fill-foreground': formatRgb(main.label),
    '--primary-fill-muted': formatRgb(main.muted),
    '--primary-fill-border': main.outlined ? 'var(--primary)' : 'transparent',
    '--primary-fill-hover': formatRgb(main.hover),
    '--primary-fill-hover-end': formatRgb(main.hoverEnd),
    '--primary-fill-hover-filter': 'none',
    '--control-hover-base': 'transparent',
    // Dark films and shadows are made for a white label.
    ...(main.darkLabel && {
      '--primary-fill-inset': 'transparent',
      '--primary-fill-inset-hover': 'transparent',
      '--label-shadow': ABSENT_SHADOW,
      '--label-shadow-soft': ABSENT_SHADOW,
      '--icon-shadow': ABSENT_SHADOW,
      '--icon-shadow-soft': ABSENT_SHADOW,
    }),
  };
}

function accentVars(config: OrgThemeConfig, accent: Rgb): OrgVars {
  const { c, h } = rgbToOklch(accent);
  const { gradient, textSurface } = themeDef(config.base);
  // Gradient controls mix these thinly, so they need more light to show a state.
  const quiet = textSurface[0] + (gradient ? 0.157 : 0);
  const tone = (l: number, most: number) =>
    formatRgb(solid({ l, c: Math.min(c, most), h }));
  const ink = asText(accent, surfacesOf(config));
  const fill = formatRgb(colouredFill(accent));
  return {
    '--interactive': formatRgb(ink),
    '--accent-ink': formatRgb(ink),
    '--secondary-ink': formatRgb(ink),
    '--secondary-ink-hover': formatRgb(lighter(ink)),
    '--chart-2': formatRgb(ink),
    '--accent': tone(quiet + 0.03, 0.06),
    '--accent-foreground': 'var(--foreground)',
    '--secondary': tone(quiet + 0.01, 0.05),
    '--secondary-foreground': 'var(--foreground)',
    '--selection': tone(0.5, 0.12),
    '--selection-foreground': 'var(--foreground)',
    '--accent-fill': fill,
    '--interactive-fill': fill,
    '--selection-fill': fill,
  };
}

// --- Shape and type ---------------------------------------------------------

type Radius = NonNullable<OrgThemeConfig['radius']>;
type HeadingFont = NonNullable<OrgThemeConfig['heading_font']>;

const radii = (
  base: string,
  control: string,
  panel: string,
  card: string,
  button: string,
): OrgVars => ({
  '--radius': base,
  '--control-radius': control,
  '--panel-radius': panel,
  '--card-radius': card,
  '--section-radius': panel,
  '--button-radius': button,
});

const RADII: Record<Radius, { label: string; vars: OrgVars }> = {
  square: { label: 'Square', vars: radii('0px', '0px', '0px', '0px', '0px') },
  small: { label: 'Small', vars: radii('4px', '2px', '6px', '6px', '4px') },
  medium: { label: 'Medium', vars: radii('8px', '4px', '10px', '12px', '6px') },
  large: { label: 'Large', vars: radii('12px', '6px', '16px', '20px', '10px') },
  round: {
    label: 'Round',
    vars: radii('16px', '8px', '24px', '24px', '9999px'),
  },
};

const heading = (
  font: string,
  weights: readonly [medium: number, semibold: number, bold: number],
  tracking: string,
  tight: string,
  sizeAdjust: string,
): OrgVars => ({
  '--heading-font': font,
  '--heading-weight-medium': `${weights[0]}`,
  '--heading-weight-semibold': `${weights[1]}`,
  '--heading-weight-bold': `${weights[2]}`,
  '--heading-tracking': tracking,
  '--heading-tracking-tight': tight,
  '--heading-size-adjust': sizeAdjust,
});

const FALLBACK = 'system-ui, Helvetica, Arial, sans-serif';

/** The settings each face has in the theme that ships it. */
const HEADING_FONTS: Record<HeadingFont, { label: string; vars: OrgVars }> = {
  system: {
    label: 'System',
    vars: heading(
      'system-ui, Avenir, Helvetica, Arial, sans-serif',
      [500, 600, 700],
      'normal',
      '-0.025em',
      'none',
    ),
  },
  inter: {
    label: 'Inter',
    vars: heading(
      `'Inter Variable', ${FALLBACK}`,
      [500, 600, 600],
      '-0.015em',
      '-0.025em',
      'none',
    ),
  },
  'sofia-sans-extra-condensed': {
    label: 'Sofia Sans Extra Condensed',
    vars: heading(
      `'Sofia Sans Extra Condensed Variable', ${FALLBACK}`,
      [600, 700, 700],
      '0.02em',
      '0.005em',
      '0.66',
    ),
  },
  nunito: {
    label: 'Nunito',
    vars: heading(
      `'Nunito Variable', ${FALLBACK}`,
      [700, 800, 800],
      '-0.01em',
      '-0.025em',
      'none',
    ),
  },
};

const options = <T extends string>(table: Record<T, { label: string }>) =>
  (Object.keys(table) as T[]).map((value) => ({
    value,
    label: table[value].label,
  }));

export const RADIUS_OPTIONS = options(RADII);
export const HEADING_FONT_OPTIONS = options(HEADING_FONTS);

// --- Theme ------------------------------------------------------------------

/** Inline variables that turn the base theme into the organization's. */
export function buildOrgThemeVars(config: OrgThemeConfig): ThemeVars {
  const tint = backgroundTint(config);
  const vars: OrgVars = {
    ...(tint && {
      '--surface-hue': `${tint.h}`,
      '--surface-chroma': `${tint.c}`,
    }),
    ...(config.primary && primaryVars(config, parseHex(config.primary))),
    ...(config.accent && accentVars(config, parseHex(config.accent))),
    // A base may hover this fill in its own primary or second colour.
    ...((config.primary || config.accent) && {
      '--accent-fill-hover':
        'color-mix(in oklab, var(--accent-fill) 90%, black)',
    }),
    ...(config.radius && RADII[config.radius].vars),
    ...(config.heading_font && HEADING_FONTS[config.heading_font].vars),
  };
  return vars as ThemeVars;
}

const LOOKALIKES = {
  dire: [0.704, 0.191, 22.2],
  radiant: [0.792, 0.209, 151.7],
  turn: [0.852, 0.199, 91.9],
} as const satisfies Record<string, ThemeDef['textSurface']>;

export type OrgThemeNote =
  | 'text-lightened'
  | 'label-dark'
  | 'fill-outlined'
  | 'fill-adjusted'
  | {
      similarTo: 'success' | 'warning' | 'error' | 'dire' | 'radiant' | 'turn';
    };

function similar(config: OrgThemeConfig, shown: readonly Rgb[]) {
  const colors = [
    ...(['success', 'warning', 'error'] as const).map(
      (name) => [name, themeColor(config, name)] as const,
    ),
    ...(['dire', 'radiant', 'turn'] as const).map((name) => {
      const [l, c, h] = LOOKALIKES[name];
      return [name, oklchToRgbClipped({ l, c, h })] as const;
    }),
  ];
  return colors
    .filter(([, color]) => shown.some((rgb) => looksAlike(rgb, color)))
    .map(([similarTo]) => ({ similarTo }));
}

/** What the derivation did with each colour, for the editor to explain. */
export function orgThemeNotes(config: OrgThemeConfig): {
  primary: OrgThemeNote[];
  accent: OrgThemeNote[];
} {
  const surfaces = surfacesOf(config);
  const fill = config.primary ? parseHex(config.primary) : null;
  const accent = config.accent ? parseHex(config.accent) : null;
  const main = fill && mainFill(config, fill, surfaces);

  const primary: OrgThemeNote[] = [];
  if (fill && main) {
    const text = asText(fill, surfaces);
    if (text !== fill) primary.push('text-lightened');
    if (main.darkLabel) primary.push('label-dark');
    if (main.outlined) primary.push('fill-outlined');
    primary.push(...similar(config, [fill, text]));
  }

  const second: OrgThemeNote[] = [];
  if (accent) {
    const text = asText(accent, surfaces);
    if (text !== accent) second.push('text-lightened');
    if (main?.endMoved || colouredFill(accent) !== accent)
      second.push('fill-adjusted');
    second.push(...similar(config, [accent, text]));
  }
  return { primary, accent: second };
}
