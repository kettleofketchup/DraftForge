import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import ts from 'typescript';
import { describe, expect, it } from 'vitest';

import {
  CONTRAST_PAIRS,
  type ContrastPair,
  type Layer,
} from '../../app/theme/contract';
import type { ThemeId } from '../../app/theme/registry';
import {
  baseNeonTokens,
  currentNeonTokens,
  measurePair,
  mergeFrozen,
  themeTokens,
} from './support/themeCss';

const APP_DIR = fileURLToPath(new URL('../../app/', import.meta.url));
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

// Computed by hand for the design document; a mismatch is a bug in the maths.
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

const TINT_CHROMAS = [0.015, 0.03, 0.045];
const TINT_HUES = Array.from({ length: 72 }, (_, i) => i * 5);

/** The worst value of every pair over all tints, by pair id. */
function measureTinted(id: ThemeId): Map<string, number> {
  const worst = new Map<string, number>();
  for (const chroma of TINT_CHROMAS)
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

type OwnTint = { token: string; alpha: number; classes: string };

/**
 * Class strings in a source. A string nested in a template literal is joined to
 * the text around it, but not to its siblings: they are branches of a condition.
 */
function classStrings(source: string): string[] {
  const found: string[] = [];
  const visit = (node: ts.Node, around: string): void => {
    if (ts.isStringLiteralLike(node)) {
      found.push(`${around} ${node.text}`.trim());
    } else if (ts.isTemplateExpression(node)) {
      const text = [
        around,
        node.head.text,
        ...node.templateSpans.map((s) => s.literal.text),
      ].join(' ');
      found.push(text.trim());
      for (const span of node.templateSpans) visit(span.expression, text);
    } else {
      ts.forEachChild(node, (child) => visit(child, around));
    }
  };
  visit(
    ts.createSourceFile('x.tsx', source, ts.ScriptTarget.Latest, false),
    '',
  );
  return found;
}

/** Each `bg-X/N` that shares a class string with `text-X`. */
function ownTints(source: string): OwnTint[] {
  const found: OwnTint[] = [];
  if (!/bg-[a-z][\w-]*\/\d/.test(source)) return found;
  for (const classes of classStrings(source)) {
    const names = classes
      .split(/\s+/)
      .map((c) => c.replace(/^.*:(?=!?[a-z-])/, '').replace(/^!|!$/g, ''));
    for (const name of names) {
      const tint = /^bg-([a-z][\w-]*)\/(\d+)$/.exec(name);
      if (!tint) continue;
      const ink = new RegExp(`^text-${tint[1]}(/\\d+)?$`);
      if (names.some((n) => ink.test(n)))
        found.push({
          token: `--${tint[1]}`,
          alpha: Number(tint[2]) / 100,
          classes,
        });
    }
  }
  return found;
}

// Plain white is not a theme token. `bg-background/N text-background` inverts a
// Kbd inside a tooltip; no tooltip holds one.
const NOT_INK = ['--white', '--background'];

const covered = ({ token, alpha }: OwnTint) =>
  CONTRAST_PAIRS.some((p) => {
    const top = p.on[p.on.length - 1];
    return p.fg.token === token && top.token === token && top.alpha === alpha;
  });

describe('text on its own tint', () => {
  it('finds variants, important marks and any quote style', () => {
    const tints = (source: string) =>
      ownTints(source).map(({ token, alpha }) => `${token}/${alpha}`);
    expect(tints(`'p-2 bg-info/15 text-info'`)).toEqual(['--info/0.15']);
    expect(
      tints('`hover:bg-error/20 data-[state=open]:!text-error ${x}`'),
    ).toEqual(['--error/0.2']);
    expect(tints(`"bg-info/15 text-info-foreground"`)).toEqual([]);
    expect(tints(`['bg-info/15', 'text-info']`)).toEqual([]);
  });

  it('reads strings nested in a template, one branch at a time', () => {
    const tints = (source: string) =>
      ownTints(source).map(({ token, alpha }) => `${token}/${alpha}`);
    expect(tints("`x ${a ? 'bg-info/15 text-info' : ''}`")).toEqual([
      '--info/0.15',
    ]);
    expect(
      tints("`x ${a ? 'bg-ban/20 text-ban' : 'bg-pick/20 text-pick'} y`"),
    ).toEqual(['--ban/0.2', '--pick/0.2']);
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
    expect(covered(tint)).toBe(false);
    expect(covered({ ...tint, alpha: 0.15 })).toBe(true);
  });

  it('has a contrast pair for every combination in the app', () => {
    const missing = readdirSync(APP_DIR, { recursive: true, encoding: 'utf8' })
      .filter((f) => /\.tsx?$/.test(f) && !/__tests__|\.test\./.test(f))
      .flatMap((file) =>
        ownTints(readFileSync(`${APP_DIR}${file}`, 'utf8'))
          .filter((t) => !NOT_INK.includes(t.token) && !covered(t))
          .map((t) => `${file}: ${t.classes}`),
      );
    expect(missing).toEqual([]);
  });
});
