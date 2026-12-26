import { readFileSync } from 'node:fs';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import floors from '../../../tests/unit/fixtures/neon-contrast-floors.json';
import {
  colorsIn,
  domainTokens,
  evalColor,
  layerColors,
  measurePair,
  paint,
  resolveValue,
  themeTokens,
  type TokenMap,
} from '../../../tests/unit/support/themeCss';
import {
  contrast,
  oklabDistance,
  oklchToRgbMapped,
  type Rgb,
  rgbToHex,
} from '../color';
import {
  CONTRAST_PAIRS,
  type ContrastPair,
  MIN_DISTANCE,
  MIN_STATE_CONTRAST,
  REQUIRED_TOKENS,
} from '../contract';
import {
  buildOrgThemeVars,
  HEADING_FONT_OPTIONS,
  ORG_VARIABLES,
  orgThemeNotes,
  parseOrgTheme,
  RADIUS_OPTIONS,
} from '../orgTheme';
import { themeDef } from '../registry';
import type { OrgThemeConfig } from '../types';
import { ORG_BASES, type OrgBase } from './orgBases';

const { warn } = vi.hoisted(() => ({ warn: vi.fn() }));
vi.mock('~/lib/logger', () => ({ getLogger: () => ({ warn }) }));

beforeEach(() => warn.mockClear());

const config = (fields: Partial<OrgThemeConfig> = {}): OrgThemeConfig => ({
  base: 'slate',
  primary: null,
  accent: null,
  background_tint: null,
  radius: null,
  heading_font: null,
  ...fields,
});

const FIXED = ['#db2777', '#0b1f3a', '#7c2d12', '#ffffff', '#000000'];
const hexOf = (l: number, c: number, h: number) =>
  rgbToHex(oklchToRgbMapped({ l, c, h }));

// Black, white and greys coincide over the hues, so the set is smaller than the grid.
const GRID = [
  ...new Set([
    ...FIXED,
    '#808080',
    ...Array.from({ length: 24 }, (_, i) => i * 15).flatMap((h) =>
      [0, 0.05, 0.12, 0.25].flatMap((c) =>
        [0, 0.15, 0.3, 0.5, 0.7, 0.9, 1].map((l) => hexOf(l, c, h)),
      ),
    ),
  ]),
];
const TINTS = [null, hexOf(0.5, 0.1, 100), hexOf(0.5, 0.1, 265)];
const CASES = ORG_BASES.flatMap((base) =>
  TINTS.map((background_tint) => ({ base, background_tint })),
);

const varsOf = (theme: OrgThemeConfig) =>
  buildOrgThemeVars(theme) as Record<string, string>;
const tokensOf = (theme: OrgThemeConfig) =>
  themeTokens(theme.base, varsOf(theme));
const rgb = (tokens: TokenMap, name: string): Rgb =>
  evalColor(resolveValue(tokens, name)).rgb;

// --- Which pairs a config changes -------------------------------------------

const referenced = (value: string) =>
  [...value.matchAll(/var\((--[\w-]+)/g)].map(([, name]) => name);

/** Every token `start` reaches through var(), not looking behind `stop`. */
function reach(
  start: readonly string[],
  maps: readonly TokenMap[],
  stop: ReadonlySet<string> = new Set(),
): Set<string> {
  const seen = new Set<string>();
  const visit = (name: string) => {
    if (seen.has(name)) return;
    seen.add(name);
    if (stop.has(name)) return;
    for (const map of maps) referenced(map.get(name) ?? '').forEach(visit);
  };
  start.forEach(visit);
  return seen;
}

interface Split {
  dependent: ContrastPair[];
  rest: ContrastPair[];
  /** Pairs drawn partly in a colour of the base theme, which has its own floor. */
  borrowed: ReadonlySet<string>;
}

/** Splits the pairs by whether they reach a variable these samples set. */
function split(base: OrgBase, samples: readonly OrgThemeConfig[]): Split {
  const all = samples.map(varsOf);
  const set = new Set(all.flatMap(Object.keys));
  const maps = [
    themeTokens(base),
    ...all.map((v) => new Map(Object.entries(v))),
  ];
  const isDependent = (pair: ContrastPair) => {
    const start = [pair.fg.token, ...pair.on.map(({ token }) => token)];
    if (pair.filter) start.push(pair.filter);
    return [...reach(start, maps)].some((name) => set.has(name));
  };
  const isBorrowed = ({ fg, on }: ContrastPair) => {
    const element = on.length > 1 ? on.slice(1) : [fg];
    const names = reach(
      element.map(({ token }) => token),
      [themeTokens(base)],
      set,
    );
    return [...names].some(
      (name) =>
        !set.has(name) &&
        REQUIRED_TOKENS.includes(name) &&
        /oklch\(|#|rgb/.test(themeTokens(base).get(name) ?? ''),
    );
  };
  return {
    dependent: CONTRAST_PAIRS.filter(isDependent),
    rest: CONTRAST_PAIRS.filter((pair) => !isDependent(pair)),
    borrowed: new Set(CONTRAST_PAIRS.filter(isBorrowed).map(({ id }) => id)),
  };
}

type Floors = Record<string, { tinted?: number; untinted?: number }>;

function floorOf({ id, min }: ContrastPair, theme: OrgThemeConfig): number {
  if (theme.base !== 'neon') return min;
  const kind = theme.background_tint ? 'tinted' : 'untinted';
  return Math.min(min, (floors as Floors)[id]?.[kind] ?? min);
}

const PRIMARY_PAIRS = [
  'label: --primary-fill-foreground on --card + --primary-fill',
  'text: --primary on --base-200',
  'tint: --primary on --base-300 + --primary/20',
  'non-text: --focus-halo on --card',
];
const ACCENT_PAIRS = [
  'label: --fill-foreground on --card + --accent-fill',
  'text: --interactive on --base-200',
  'tint: --secondary-ink on --base-300 + --secondary-ink/20',
];

function contrastProblems(
  theme: OrgThemeConfig,
  tokens: TokenMap,
  { dependent, borrowed }: Split,
): string[] {
  return dependent.flatMap((pair) => {
    const value = measurePair(tokens, pair);
    const needed = borrowed.has(pair.id) ? floorOf(pair, theme) : pair.min;
    return value >= needed
      ? []
      : [`${pair.id}: ${value.toFixed(2)}, needs ${needed}`];
  });
}

const FORBIDDEN_VALUE = /NaN|undefined|Infinity|null|^\s*$/;

function valueProblems(theme: OrgThemeConfig): string[] {
  const inputs = [theme.primary, theme.accent, theme.background_tint].filter(
    (hex) => hex !== null,
  );
  return Object.entries(varsOf(theme)).flatMap(([name, value]) => [
    ...((ORG_VARIABLES as readonly string[]).includes(name)
      ? []
      : [`${name} is not listed`]),
    ...(FORBIDDEN_VALUE.test(value) ||
    inputs.some((hex) => value.toLowerCase().includes(hex.slice(1)))
      ? [`${name}: ${value}`]
      : []),
  ]);
}

const DARK_LABEL_SHADOWS = [
  '--label-shadow',
  '--label-shadow-soft',
  '--icon-shadow',
  '--icon-shadow-soft',
];

function mainButtonProblems(theme: OrgThemeConfig, tokens: TokenMap): string[] {
  const problems: string[] = [];
  const check = (ok: boolean, message: string) => {
    if (!ok) problems.push(message);
  };
  const label = rgb(tokens, '--primary-fill-foreground');
  const ends = ['--primary-fill', '--primary-fill-end'].map((name) =>
    rgb(tokens, name),
  );
  const hovers = ['--primary-fill-hover', '--primary-fill-hover-end'].map(
    (name) => rgb(tokens, name),
  );
  check(rgbToHex(ends[0]) === theme.primary, 'the fill is not the input');
  ends.forEach((end, i) => {
    const change = contrast(end, hovers[i]);
    check(change >= MIN_STATE_CONTRAST, `hover changes ${change.toFixed(2)}`);
    check(contrast(label, hovers[i]) >= 4.5, 'label is lost on hover');
  });
  const lost = ends.some((end) =>
    ['--card', '--base-200'].some(
      (surface) => contrast(end, rgb(tokens, surface)) < 3,
    ),
  );
  const [border] = layerColors(tokens, { token: '--primary-fill-border' });
  check(border.a > 0 === lost, `outline ${border.a}, fill lost ${lost}`);
  const darkLabel = contrast(label, [1, 1, 1]) > contrast(label, [0, 0, 0]);
  if (darkLabel)
    for (const name of DARK_LABEL_SHADOWS)
      check(tokens.get(name) === '0 0 0 transparent', `${name} stays`);
  const near =
    oklabDistance(rgb(tokens, '--primary'), rgb(tokens, '--foreground')) <
    MIN_DISTANCE;
  check(
    tokens.get('--link-cue') === (near ? 'underline' : 'none'),
    `link cue ${tokens.get('--link-cue')}`,
  );
  return problems;
}

/** A plain control shows its hover state on at least one end of its gradient. */
function controlProblems(tokens: TokenMap): string[] {
  const onCard = (token: string) =>
    paint(tokens, [{ token: '--card' }, { token }]).map((c) => c.rgb);
  return ['--brand-control-bg', '--brand-secondary-bg'].flatMap((token) => {
    const hovers = onCard(`${token}-hover`);
    const change = Math.max(
      ...onCard(token).map((end, i) => contrast(end, hovers[i])),
    );
    return change >= MIN_STATE_CONTRAST - 1e-9
      ? []
      : [`${token} hover changes ${change.toFixed(3)}`];
  });
}

/** Failures of every theme, a few of each kind being enough to act on. */
function failures(
  themes: readonly OrgThemeConfig[],
  check: (theme: OrgThemeConfig, tokens: TokenMap) => string[],
): string[] {
  return themes
    .flatMap((theme) =>
      [...check(theme, tokensOf(theme)), ...valueProblems(theme)].map(
        (problem) => `${theme.primary} ${theme.accent}: ${problem}`,
      ),
    )
    .slice(0, 40);
}

// --- The grid ---------------------------------------------------------------

describe.each(CASES)('$base tinted $background_tint', (scope) => {
  const all = (key: 'primary' | 'accent') =>
    GRID.map((hex) => config({ ...scope, [key]: hex }));
  const samples = (key: 'primary' | 'accent') =>
    ['#ffffff', '#000000'].map((hex) =>
      config({ base: scope.base, [key]: hex }),
    );

  it('any primary stays readable', { timeout: 60_000 }, () => {
    const pairs = split(scope.base, samples('primary'));
    const ids = pairs.dependent.map(({ id }) => id);
    expect(ids).toEqual(expect.arrayContaining(PRIMARY_PAIRS));
    expect(
      failures(all('primary'), (theme, tokens) => [
        ...contrastProblems(theme, tokens, pairs),
        ...mainButtonProblems(theme, tokens),
      ]),
    ).toEqual([]);
  });

  it('any second colour stays readable', { timeout: 60_000 }, () => {
    const pairs = split(scope.base, samples('accent'));
    const ids = pairs.dependent.map(({ id }) => id);
    expect(ids).toEqual(expect.arrayContaining(ACCENT_PAIRS));
    expect(
      failures(all('accent'), (theme, tokens) => [
        ...contrastProblems(theme, tokens, pairs),
        ...controlProblems(tokens),
      ]),
    ).toEqual([]);
  });

  it('primary and second colour together stay readable', () => {
    const themes = [
      ['#db2777', '#facc15'],
      ['#0b1f3a', '#facc15'],
      ['#facc15', '#0b1f3a'],
      ['#ffffff', '#000000'],
      ['#000000', '#ffffff'],
      ['#777777', '#7c2d12'],
      ['#7c2d12', '#22c55e'],
    ].map(([primary, accent]) => config({ ...scope, primary, accent }));
    const pairs = split(
      scope.base,
      themes.map((theme) => ({ ...theme, background_tint: null })),
    );
    expect(
      failures(themes, (theme, tokens) => [
        ...contrastProblems(theme, tokens, pairs),
        ...controlProblems(tokens),
        ...mainButtonProblems(theme, tokens),
      ]),
    ).toEqual([]);
  });

  it('leaves the other pairs as the base theme has them', () => {
    const theme = config(scope);
    const pairs = split(scope.base, [
      ...samples('primary'),
      ...samples('accent'),
    ]);
    expect(pairs.rest.length).toBeGreaterThan(0);
    const tokens = tokensOf(theme);
    const low = pairs.rest.flatMap((pair) => {
      const value = measurePair(tokens, pair);
      return value >= floorOf(pair, theme)
        ? []
        : [`${pair.id}: ${value.toFixed(2)}`];
    });
    expect(low).toEqual([]);
  });
});

// Neon only: at 45% the warning fill misses 4.5:1 on a grey surface too (4.49),
// so no tint can keep it. The recorded tinted floor holds it instead.
const LOST_WITHOUT_CHROMA =
  'label: --fill-foreground on --base-200 + --warning-fill/45';

it.each(ORG_BASES)(
  '%s keeps what passes untinted under its strongest tint',
  (base) => {
    const passing = CONTRAST_PAIRS.filter(
      (pair) =>
        pair.id !== LOST_WITHOUT_CHROMA &&
        measurePair(themeTokens(base), pair) >= pair.min,
    );
    const lost = Array.from({ length: 24 }, (_, i) => i * 15).flatMap((h) => {
      const background_tint = hexOf(0.6, 0.1, h);
      const tokens = tokensOf(config({ base, background_tint }));
      return passing
        .filter((pair) => measurePair(tokens, pair) < pair.min)
        .map(({ id }) => `${h}: ${id}`);
    });
    expect(lost).toEqual([]);
  },
);

// --- Single rules -----------------------------------------------------------

describe('buildOrgThemeVars', () => {
  it('sets nothing for a bare base', () => {
    for (const base of ORG_BASES) expect(varsOf(config({ base }))).toEqual({});
  });

  it('keeps a dark fill and outlines it', () => {
    for (const base of ORG_BASES) {
      const vars = varsOf(config({ base, primary: '#0b1f3a' }));
      expect(vars['--primary-fill']).toBe('rgb(11 31 58)');
      expect(vars['--primary-fill-border']).toBe('var(--primary)');
    }
    expect(
      varsOf(config({ primary: '#db2777' }))['--primary-fill-border'],
    ).toBe('transparent');
  });

  it.each([
    ['aegis', '--card-edge'],
    ['aegis', '--accent-ink'],
    ['tidal', '--selection'],
  ] as const)('carries the primary into the %s %s', (base, name) => {
    const shown = (tokens: TokenMap) =>
      colorsIn(resolveValue(tokens, name))[0].rgb;
    const theme = config({ base, primary: '#3b82f6' });
    expect(
      oklabDistance(shown(tokensOf(theme)), shown(themeTokens(base))),
    ).toBeGreaterThan(MIN_DISTANCE);
  });

  it('gives a gradient base a second end, and a flat one none', () => {
    for (const base of ORG_BASES) {
      const vars = varsOf(config({ base, primary: '#db2777' }));
      expect(vars['--primary-fill'] !== vars['--primary-fill-end']).toBe(
        themeDef(base).gradient,
      );
    }
  });

  it.each(['#808080', '#000000', '#ffffff'])(
    'makes %s, which has no hue, a neutral tint',
    (hex) => {
      for (const base of ORG_BASES) {
        const theme = config({
          base,
          background_tint: hex,
          accent: hex,
          primary: hex,
        });
        const vars = varsOf(theme);
        expect(vars['--surface-chroma']).toBe('0');
        expect(vars['--surface-hue']).toBe('0');
        expect(valueProblems(theme)).toEqual([]);
        expect(() =>
          CONTRAST_PAIRS.forEach((pair) => measurePair(tokensOf(theme), pair)),
        ).not.toThrow();
      }
    },
  );

  it('carries the tint to edges, unless a second colour sets them', () => {
    const theme = config({ base: 'aegis', background_tint: '#1e3a5f' });
    const tokens = tokensOf(theme);
    const channels = (map: TokenMap, name: string) =>
      /^oklch\(\s*[\d.]+ ([\d.]+ [\d.]+)\s*\)$/.exec(
        resolveValue(map, name),
      )?.[1] ?? null;
    const tint = channels(tokens, '--card');
    expect(tint).not.toBeNull();
    for (const name of ['--border', '--sidebar-border', '--field-border'])
      expect(channels(tokens, name), name).toBe(tint);
    expect(channels(tokens, '--secondary')).toBe(tint);

    const accent = { ...theme, accent: '#7c2d12' };
    for (const name of ['--accent', '--secondary'])
      expect(resolveValue(tokensOf(accent), name), name).toBe(
        varsOf(accent)[name],
      );
  });

  it('sets no status or domain colour', () => {
    const status = REQUIRED_TOKENS.filter((name) =>
      /^--(success|warning|error|info|destructive)/.test(name),
    );
    const fixed = [...status, ...domainTokens().keys()];
    expect(ORG_VARIABLES.filter((name) => fixed.includes(name))).toEqual([]);
  });

  it('squares every corner', () => {
    const vars = varsOf(config({ base: 'tidal', radius: 'square' }));
    expect(Object.keys(vars)).toHaveLength(6);
    expect(new Set(Object.values(vars))).toEqual(new Set(['0px']));
  });

  it('keeps a check box square-ish in the roundest theme', () => {
    const css = readFileSync(new URL('../../app.css', import.meta.url), 'utf8');
    const formula =
      /--radius-sm: min\(6px, max\(0px, calc\(var\(--radius\) - 4px\)\)\);/;
    expect(css).toMatch(formula);
    const vars = varsOf(config({ radius: 'round' }));
    expect(vars['--radius']).toMatch(/^\d+px$/);
    expect(Math.min(6, parseFloat(vars['--radius']) - 4)).toBe(6);
  });

  it('sets every variable of a shape or heading choice together', () => {
    const keys = (fields: Partial<OrgThemeConfig>) =>
      Object.keys(varsOf(config(fields))).sort();
    const pick = (pattern: RegExp) =>
      ORG_VARIABLES.filter((name) => pattern.test(name)).sort();
    for (const { value } of RADIUS_OPTIONS)
      expect(keys({ radius: value })).toEqual(pick(/radius$/));
    for (const { value } of HEADING_FONT_OPTIONS)
      expect(keys({ heading_font: value })).toEqual(pick(/^--heading-/));
  });

  it.each([
    ['inter', 'slate'],
    ['sofia-sans-extra-condensed', 'aegis'],
    ['nunito', 'tidal'],
    ['system', 'neon'],
  ] as const)('sets %s as %s does', (heading_font, base) => {
    const theme = themeTokens(base);
    for (const [name, value] of Object.entries(
      varsOf(config({ heading_font })),
    ))
      if (name === '--heading-font')
        expect(value.split(',')[0]).toBe(
          resolveValue(theme, name).split(',')[0].trim(),
        );
      else expect(value, name).toBe(resolveValue(theme, name));
  });
});

describe('orgThemeNotes', () => {
  it('explains a dark primary', () => {
    const { primary, accent } = orgThemeNotes(config({ primary: '#0b1f3a' }));
    expect(primary).toEqual(['text-lightened', 'fill-outlined']);
    expect(accent).toEqual([]);
  });

  it.each(ORG_BASES)('warns about a yellow on %s', (base) => {
    const { primary } = orgThemeNotes(config({ base, primary: '#facc15' }));
    expect(primary).toEqual(
      expect.arrayContaining(['label-dark', { similarTo: 'warning' }]),
    );
  });

  it('tells when a second colour was darkened for its label', () => {
    expect(orgThemeNotes(config({ accent: '#22c55e' })).accent).toEqual(
      expect.arrayContaining(['fill-adjusted', { similarTo: 'success' }]),
    );
  });

  it('is quiet about a colour used as it is', () => {
    expect(orgThemeNotes(config({ primary: '#c4b5fd' })).primary).toEqual([
      'label-dark',
    ]);
    expect(orgThemeNotes(config())).toEqual({ primary: [], accent: [] });
  });

  it.each(ORG_BASES)('compares with the colours %s shows', (base) => {
    const tokens = themeTokens(base);
    for (const name of ['success', 'warning', 'dire', 'radiant', 'turn']) {
      const primary = rgbToHex(rgb(tokens, `--${name}`));
      expect(orgThemeNotes(config({ base, primary })).primary).toContainEqual({
        similarTo: name,
      });
    }
  });
});

describe('parseOrgTheme', () => {
  const stored = config({ primary: '#c2410c', radius: 'small' });

  it('returns a usable theme without keys it does not know', () => {
    expect(parseOrgTheme({ ...stored, from_the_future: 1 })).toEqual(stored);
    expect(warn).not.toHaveBeenCalled();
  });

  it.each([null, undefined])('takes %s as no theme', (raw) => {
    expect(parseOrgTheme(raw)).toBeNull();
    expect(warn).not.toHaveBeenCalled();
  });

  it.each([
    ['unknown base', { ...stored, base: 'gone' }],
    ['unknown font', { ...stored, heading_font: 'comic-sans' }],
    ['unknown radius', { ...stored, radius: 'huge' }],
    ['bad colour', { ...stored, primary: 'red;}' }],
    ['string', 'neon'],
    ['array', [stored]],
  ])('refuses an %s and says so', (_label, raw) => {
    expect(parseOrgTheme(raw)).toBeNull();
    expect(warn).toHaveBeenCalledWith('org_theme_unusable', expect.anything());
  });

  it('logs field names, never values', () => {
    parseOrgTheme({ ...stored, primary: 'red;}' });
    expect(warn).toHaveBeenCalledWith('org_theme_unusable', {
      fields: ['primary'],
    });
  });
});

it('offers every radius and font with a label', () => {
  expect(RADIUS_OPTIONS.map(({ value }) => value)).toEqual([
    'square',
    'small',
    'medium',
    'large',
    'round',
  ]);
  expect(HEADING_FONT_OPTIONS.every(({ label }) => label.length > 0)).toBe(
    true,
  );
});
