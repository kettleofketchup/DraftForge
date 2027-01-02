import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { contrast, oklabDistance, type Rgb } from '../../app/theme/color';
import {
  CONTRAST_PAIRS,
  type ContrastPair,
  DISTINCT_FROM_PRIMARY,
  type Layer,
  MAX_TINT_CHROMA,
  MIN_DISTANCE,
} from '../../app/theme/contract';
import { themeDef, type ThemeId, THEMES } from '../../app/theme/registry';
import {
  appSources,
  classStrings,
  joinedClasses,
  splitClass,
} from './support/classStrings';
import {
  baseNeonTokens,
  currentNeonTokens,
  evalColor,
  measurePair,
  mergeFrozen,
  paint,
  resolveValue,
  themeTokens,
} from './support/themeCss';

const FIXTURE = fileURLToPath(
  new URL('./fixtures/neon-contrast-floors.json', import.meta.url),
);
const WRITE = process.env.WRITE_NEON_BASELINE === '1';

/** Lowest contrast neon may have, as designed and under an organization's tint. */
type Floor = { untinted?: number; tinted?: number };
type Floors = Record<string, Floor>;

const readFloors = (): Floors =>
  existsSync(FIXTURE)
    ? (JSON.parse(readFileSync(FIXTURE, 'utf8')) as Floors)
    : {};

const pair = (fields: Partial<ContrastPair>): ContrastPair => ({
  id: 'test',
  group: 'label',
  fg: { token: '--white' },
  on: [{ token: '--black' }],
  min: 4.5,
  ...fields,
});

describe('measurePair', () => {
  const tokens = new Map([
    ['--white', '#ffffff'],
    ['--black', '#000000'],
    ['--grey', '#808080'],
    ['--none', 'none'],
    ['--initial', 'initial'],
    ['--ends', 'linear-gradient(to right, #000000, #ffffff 40%, #808080)'],
    ['--half', 'color-mix(in oklab, #ffffff 50%, transparent)'],
    ['--disabled-opacity', '0.5'],
    ['--dim', 'brightness(0.5)'],
  ]);
  const measure = (fields: Partial<ContrastPair>) =>
    measurePair(tokens, pair(fields));

  it('measures a label on a page', () => {
    expect(measure({})).toBeCloseTo(21, 5);
  });

  it('blends translucent layers, whether by token or by alpha', () => {
    const byAlpha = measure({
      on: [{ token: '--black' }, { token: '--white', alpha: 0.5 }],
    });
    expect(byAlpha).toBeCloseTo(3.95, 1);
    expect(
      measure({ on: [{ token: '--black' }, { token: '--half' }] }),
    ).toBeCloseTo(byAlpha, 5);
  });

  it('blends a translucent label over what is under it', () => {
    expect(measure({ fg: { token: '--white', alpha: 0.5 } })).toBeCloseTo(
      5.32,
      1,
    );
  });

  it('takes the worst gradient stop, and skips absent images', () => {
    expect(
      measure({ on: [{ token: '--black' }, { token: '--ends' }] }),
    ).toBeCloseTo(1, 5);
    for (const token of ['--none', '--initial'])
      expect(measure({ on: [{ token: '--black' }, { token }] })).toBeCloseTo(
        21,
        5,
      );
  });

  it('filters the element and its label, not the page', () => {
    // Label and fill halve; as fills only the label would keep 21.
    expect(
      measure({
        on: [{ token: '--white' }, { token: '--black' }],
        filter: '--dim',
      }),
    ).toBeCloseTo(5.32, 1);
    expect(measure({ filter: '--none' })).toBeCloseTo(21, 5);
  });

  it('fades a disabled element towards the page', () => {
    const fields = {
      on: [{ token: '--white' }, { token: '--black' }],
    } satisfies Partial<ContrastPair>;
    expect(measure(fields)).toBeCloseTo(21, 5);
    expect(measure({ ...fields, group: 'disabled' })).toBeCloseTo(3.95, 1);
  });

  it('rejects a translucent page', () => {
    expect(() => measure({ on: [{ token: '--half' }] })).toThrow(/translucent/);
  });
});

describe('CONTRAST_PAIRS', () => {
  it('has unique ids', () => {
    const ids = CONTRAST_PAIRS.map(({ id }) => id);
    expect(ids.filter((id, i) => ids.indexOf(id) !== i)).toEqual([]);
  });

  it('measures every pair on neon', () => {
    const tokens = currentNeonTokens();
    for (const p of CONTRAST_PAIRS) {
      const value = measurePair(tokens, p);
      expect(value, p.id).toBeGreaterThanOrEqual(1);
      expect(value, p.id).toBeLessThanOrEqual(21);
    }
  });

  it('asks 3:1 only of disabled labels and non-text', () => {
    for (const { id, group, min } of CONTRAST_PAIRS)
      expect(min, id).toBe(
        group === 'disabled' || group === 'non-text' ? 3 : 4.5,
      );
  });
});

const only = (tokens: string, on: Layer[]) =>
  CONTRAST_PAIRS.find(
    (p) =>
      p.fg.token === tokens &&
      p.fg.alpha === undefined &&
      JSON.stringify(p.on) === JSON.stringify(on),
  ) ?? expect.unreachable(`no pair ${tokens} on ${JSON.stringify(on)}`);

// Computed by hand; a mismatch is a bug in the maths.
it.each<[string, Layer[], number]>([
  ['--primary', [{ token: '--base-200' }], 3.97],
  ['--muted-foreground', [{ token: '--base-200' }], 4.3],
  [
    '--fill-foreground',
    [{ token: '--card' }, { token: '--destructive-fill' }],
    3.75,
  ],
  [
    '--primary-fill-foreground',
    [{ token: '--card' }, { token: '--primary-fill' }],
    4.4,
  ],
  [
    '--primary-fill-foreground',
    [{ token: '--card' }, { token: '--primary-fill-end' }],
    3.76,
  ],
  [
    '--primary',
    [{ token: '--card' }, { token: '--primary', alpha: 0.2 }],
    3.72,
  ],
  ['--accent-ink', [{ token: '--card' }], 2.84],
  ['--error', [{ token: '--base-300' }, { token: '--error', alpha: 0.2 }], 3.0],
])('neon %s on %j measures about %d', (fg, on, expected) => {
  const measured = measurePair(currentNeonTokens(), only(fg, on));
  expect(Math.abs(measured - expected)).toBeLessThanOrEqual(0.05);
});

/** A pale error colour mixed over a surface of the opposite hue comes out grey.
 * Neon's error surface fades into violet on purpose. */
it.each(
  THEMES.filter(({ id }) => id !== 'neon').flatMap(({ id }) =>
    ['--brand-error-bg', '--error-strong-bg'].flatMap((token) =>
      ['--background', '--card'].map((surface) => ({ id, token, surface })),
    ),
  ),
)('$id $token stays red on $surface', ({ id, token, surface }) => {
  const painted = paint(themeTokens(id), [{ token: surface }, { token }]);
  for (const { rgb } of painted) {
    const [r, g] = rgb;
    expect(r - g).toBeGreaterThan(0.03);
  }
});

/** From a neutral tint to the strongest the theme allows. */
const tintChromas = (id: ThemeId) =>
  [0, 1 / 3, 2 / 3, 1].map(
    (share) => share * (themeDef(id).maxTintChroma ?? MAX_TINT_CHROMA),
  );
const TINT_HUES = Array.from({ length: 72 }, (_, i) => i * 5);

/** The worst value of every pair over all tints, by pair id. */
function measureTinted(id: ThemeId): Map<string, number> {
  const worst = new Map<string, number>();
  for (const chroma of tintChromas(id))
    for (const hue of TINT_HUES) {
      const tokens = themeTokens(id, {
        '--surface-hue': `${hue}`,
        '--surface-chroma': `${chroma}`,
      });
      for (const p of CONTRAST_PAIRS)
        worst.set(
          p.id,
          Math.min(worst.get(p.id) ?? Infinity, measurePair(tokens, p)),
        );
    }
  return worst;
}

const neonTinted = measureTinted('neon');

/** Adds what is missing; a recorded value never changes. */
function mergeFloors(existing: Floors, computed: Floors): Floors {
  return Object.fromEntries(
    [...new Set([...Object.keys(existing), ...Object.keys(computed)])]
      .sort()
      .map((id) => {
        try {
          return [id, mergeFrozen(existing[id] ?? {}, computed[id] ?? {})];
        } catch (cause) {
          throw new Error(id, { cause });
        }
      }),
  );
}

it('floors gain a field but never change one', () => {
  expect(
    mergeFloors({ a: { untinted: 3 } }, { a: { tinted: 2 }, b: { tinted: 4 } }),
  ).toEqual({ a: { untinted: 3, tinted: 2 }, b: { tinted: 4 } });
  expect(() => mergeFloors({ a: { tinted: 3 } }, { a: { tinted: 2 } })).toThrow(
    'a',
  );
});

// Needs the base commit, which CI does not have. Its surfaces cannot be tinted,
// so tinted floors come from the working tree; theme-parity proves both equal.
it.runIf(WRITE)('writes the floors of the base commit', () => {
  const tokens = baseNeonTokens();
  const computed: Floors = {};
  for (const p of CONTRAST_PAIRS) {
    const value = measurePair(tokens, p);
    const tinted = neonTinted.get(p.id) ?? Infinity;
    const floor = {
      ...(value < p.min && { untinted: Math.floor(value * 100) / 100 }),
      ...(tinted < p.min && { tinted: Math.floor(tinted * 100) / 100 }),
    };
    if (Object.keys(floor).length) computed[p.id] = floor;
  }
  writeFileSync(
    FIXTURE,
    `${JSON.stringify(mergeFloors(readFloors(), computed), null, 2)}\n`,
  );
});

it('neon meets every minimum, or its recorded floor', () => {
  const tokens = currentNeonTokens();
  const floors = readFloors();
  expect(Object.keys(floors).length).toBeGreaterThan(0);
  const failures = CONTRAST_PAIRS.flatMap((p) =>
    [
      { kind: 'untinted', value: measurePair(tokens, p) } as const,
      { kind: 'tinted', value: neonTinted.get(p.id) ?? 0 } as const,
    ].flatMap(({ kind, value }) => {
      const needed = Math.min(p.min, floors[p.id]?.[kind] ?? p.min);
      return value >= needed
        ? []
        : [`${p.id}, ${kind}: ${value.toFixed(2)}, needs ${needed}`];
    }),
  );
  expect(failures).toEqual([]);
});

// --- Every other theme: no exceptions ---------------------------------------

const MAX_TEXT_SURFACE_LIGHTNESS = 0.32;
const MAX_DISABLED_CONTRAST = 1.5;
/** Tells primary from red without seeing hue. */
const MIN_RED_CONTRAST = 1.25;
const REDS = ['--destructive', '--ban', '--dire'];
const MIN_SECONDARY_DISTANCE = 0.3;

const shortfalls = (values: ReadonlyMap<string, number>) =>
  CONTRAST_PAIRS.flatMap(({ id, min }) => {
    const value = values.get(id) ?? 0;
    return value >= min ? [] : [`${id}: ${value.toFixed(2)}, needs ${min}`];
  });

describe.each(
  THEMES.map(({ id }): ThemeId => id).filter((id) => id !== 'neon'),
)('%s', (id) => {
  const tokens = themeTokens(id);
  const rgb = (token: string): Rgb =>
    evalColor(resolveValue(tokens, token)).rgb;
  const near = (token: string, others: readonly string[]) =>
    others.flatMap((other) => {
      const distance = oklabDistance(rgb(token), rgb(other));
      return distance >= MIN_DISTANCE
        ? []
        : [`${token} is ${distance.toFixed(3)} from ${other}`];
    });

  it('meets every contrast pair', () => {
    expect(
      shortfalls(
        new Map(CONTRAST_PAIRS.map((p) => [p.id, measurePair(tokens, p)])),
      ),
    ).toEqual([]);
  });

  it('meets every contrast pair under every tint', () => {
    expect(shortfalls(measureTinted(id))).toEqual([]);
  });

  it('keeps a disabled button quiet on a card', () => {
    const [card] = paint(tokens, [{ token: '--card' }]);
    for (const { rgb: fill } of paint(tokens, [
      { token: '--card' },
      { token: '--disabled-bg' },
    ]))
      expect(contrast(fill, card.rgb)).toBeLessThanOrEqual(
        MAX_DISABLED_CONTRAST,
      );
  });

  it('keeps the lightest text surface dark', () => {
    // theme-contract ties the registry entry to --base-200.
    const [l] = themeDef(id).textSurface;
    expect(l).toBeLessThanOrEqual(MAX_TEXT_SURFACE_LIGHTNESS);
  });

  it('has a primary that nothing else can be taken for', () => {
    expect(near('--primary', DISTINCT_FROM_PRIMARY)).toEqual([]);
    for (const red of REDS)
      expect(contrast(rgb('--primary'), rgb(red)), red).toBeGreaterThanOrEqual(
        MIN_RED_CONTRAST,
      );
  });

  it('keeps secondary away from the main action and inks from status', () => {
    expect(
      oklabDistance(rgb('--secondary'), rgb('--primary-fill')),
    ).toBeGreaterThanOrEqual(MIN_SECONDARY_DISTANCE);
    for (const ink of ['--interactive', '--secondary-ink', '--accent-ink'])
      expect(near(ink, ['--success', '--warning', '--destructive'])).toEqual(
        [],
      );
  });
});

/** A colour behind text, as the classes of the app write it. */
type Fill = { token: string; alpha?: number; classes: string };

/** `--x` or `--x-ink`: domain colours have a separate text form. */
const inksOf = (token: string) => [token, `${token}-ink`];

/** Each `bg-X/N` that shares a class string with `text-X` or `text-X-ink`. */
function ownTints(source: string): Fill[] {
  if (!/bg-[a-z][\w-]*\/\d/.test(source)) return [];
  return classStrings(source).flatMap(({ classes }) => {
    const names = classes.split(/\s+/).map((c) => splitClass(c).utility);
    return names.flatMap((name) => {
      const tint = /^bg-([a-z][\w-]*)\/(\d+)$/.exec(name);
      if (!tint) return [];
      const ink = new RegExp(`^text-${tint[1]}(-ink)?(/\\d+)?$`);
      return names.some((n) => ink.test(n))
        ? [{ token: `--${tint[1]}`, alpha: Number(tint[2]) / 100, classes }]
        : [];
    });
  });
}

/** Each `bg-*-fill` under the shared label colour. */
function labelledFills(source: string): Fill[] {
  if (!source.includes('text-fill-foreground')) return [];
  return joinedClasses(source).flatMap((classes) => {
    const names = classes.split(/\s+/).map((c) => splitClass(c).utility);
    if (!names.includes('text-fill-foreground')) return [];
    return names.flatMap((name) => {
      const fill = /^bg-([a-z-]+-fill(?:-hover)?)(?:\/(\d+))?$/.exec(name);
      if (!fill) return [];
      const alpha = fill[2] ? Number(fill[2]) / 100 : undefined;
      return [{ token: `--${fill[1]}`, alpha, classes }];
    });
  });
}

const isOn = (p: ContrastPair, { token, alpha }: Fill) => {
  const top = p.on[p.on.length - 1];
  return top.token === token && top.alpha === alpha;
};

const tintCovered = (tint: Fill) =>
  CONTRAST_PAIRS.some(
    (p) => inksOf(tint.token).includes(p.fg.token) && isOn(p, tint),
  );

const fillCovered = (fill: Fill) =>
  CONTRAST_PAIRS.some(
    (p) =>
      p.group === 'label' &&
      p.fg.token === '--fill-foreground' &&
      isOn(p, fill),
  );

const listed = (fills: Fill[]) =>
  fills.map(({ token, alpha }) => `${token}/${alpha ?? 1}`);

const uncovered = (
  find: (source: string) => Fill[],
  covered: (fill: Fill) => boolean,
) =>
  appSources().flatMap(({ file, source }) =>
    find(source)
      .filter((fill) => !covered(fill))
      .map((fill) => `${file}: ${fill.classes}`),
  );

// `bg-background/N text-background` inverts a Kbd inside a tooltip; no tooltip
// holds one.
const NOT_INK = ['--background'];

describe('text on its own tint', () => {
  it('finds variants, important marks, inks and any quote style', () => {
    expect(listed(ownTints(`'p-2 bg-info/15 text-info'`))).toEqual([
      '--info/0.15',
    ]);
    expect(
      listed(
        ownTints('`hover:bg-error/20 data-[state=open]:!text-error ${x}`'),
      ),
    ).toEqual(['--error/0.2']);
    expect(listed(ownTints(`'bg-ban/20 text-ban-ink'`))).toEqual(['--ban/0.2']);
    expect(ownTints(`"bg-info/15 text-info-foreground"`)).toEqual([]);
    expect(ownTints(`['bg-info/15', 'text-info']`)).toEqual([]);
  });

  it('reads strings nested in a template, one branch at a time', () => {
    const tints = (source: string) => listed(ownTints(source));
    expect(tints("`x ${a ? 'bg-info/15 text-info' : ''}`")).toEqual([
      '--info/0.15',
    ]);
    expect(
      tints("`x ${a ? 'bg-error/20 text-error' : 'bg-pick/20 text-pick'} y`"),
    ).toEqual(['--error/0.2', '--pick/0.2']);
    expect(tints("`bg-info/15 ${a ? 'text-info' : 'p-2'}`")).toEqual([
      '--info/0.15',
    ]);
    expect(tints("`x ${a ? 'bg-info/15' : 'text-info'}`")).toEqual([]);
    expect(tints("`x ${a ? `y ${b && 'bg-info/15 text-info'}` : ''}`")).toEqual(
      ['--info/0.15'],
    );
  });

  it('notices a combination without a pair', () => {
    const [tint] = ownTints(`'bg-info/37 text-info'`);
    expect(tintCovered(tint)).toBe(false);
    expect(tintCovered({ ...tint, alpha: 0.15 })).toBe(true);
  });

  it('has a contrast pair for every combination in the app', () => {
    expect(
      uncovered(ownTints, (t) => NOT_INK.includes(t.token) || tintCovered(t)),
    ).toEqual([]);
  });
});

describe('labels on coloured fills', () => {
  it('finds fills in strings, variants, templates and cn() calls', () => {
    expect(
      listed(
        labelledFills(
          `'bg-success-fill/45 hover:bg-accent-fill-hover text-fill-foreground'`,
        ),
      ),
    ).toEqual(['--success-fill/0.45', '--accent-fill-hover/1']);
    expect(
      listed(
        labelledFills(
          "cn('text-fill-foreground', on && 'dark:bg-destructive-fill')",
        ),
      ),
    ).toEqual(['--destructive-fill/1']);
    expect(
      listed(
        labelledFills("`text-fill-foreground ${a ? 'bg-info-fill' : ''}`"),
      ),
    ).toEqual(['--info-fill/1']);
    expect(
      labelledFills(`['bg-info-fill', 'text-fill-foreground', 'bg-info-fill']`),
    ).toEqual([]);
  });

  it('notices a fill without a pair', () => {
    const [fill] = labelledFills(`'bg-success-fill/37 text-fill-foreground'`);
    expect(fillCovered(fill)).toBe(false);
    expect(fillCovered({ ...fill, alpha: 0.45 })).toBe(true);
  });

  it('every label on a coloured fill has a contrast pair', () => {
    expect(uncovered(labelledFills, fillCovered)).toEqual([]);
  });
});
