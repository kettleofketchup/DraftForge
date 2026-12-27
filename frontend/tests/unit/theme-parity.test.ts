import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import {
  NEON_BASE_EXPR,
  NEON_BASE_SOURCE,
  REMOVED_BASE_TOKENS,
  RENAMED_BASE_TOKENS,
} from './support/neonBase';
import {
  baseCss,
  baseNeonTokens,
  compiledClassValue,
  currentNeonTokens,
  declarations,
  evalColor,
  mergeFrozen,
  resolveFrozen,
  resolveText,
  resolveValue,
  sameValue,
  tokenDrift,
  type TokenMap,
} from './support/themeCss';

const FIXTURE = fileURLToPath(
  new URL('./fixtures/neon-tokens.json', import.meta.url),
);
const WRITE = process.env.WRITE_NEON_BASELINE === '1';

const readFixture = () =>
  existsSync(FIXTURE)
    ? (JSON.parse(readFileSync(FIXTURE, 'utf8')) as Record<string, string>)
    : {};

const tokens = (entries: Record<string, string>): TokenMap =>
  new Map(Object.entries(entries));

describe('declarations', () => {
  const css = `
    /* .a { --x: comment; } */
    :root { --x: 1; body[data-y] { --x: nested; } }
    @layer base { :root { --y: url("a;b{}"); } }
    .dark, .night { --x: 2; }
    .dark:hover { --x: 3 }
  `;

  it('reads matching rules in order, ignoring comments and nested rules', () => {
    expect([...declarations(css, /^:root$/)]).toEqual([
      ['--x', '1'],
      ['--y', 'url("a;b{}")'],
    ]);
  });

  it('matches one selector of a list', () => {
    expect(declarations(css, /^\.night$/).get('--x')).toBe('2');
    expect(declarations(css, /^\.dark$/).get('--x')).toBe('2');
  });
});

describe('resolveValue', () => {
  it('substitutes nested references', () => {
    const map = tokens({
      '--a': 'var(--b)',
      '--b': 'calc(var(--c) - 2px)',
      '--c': '8px',
    });
    expect(resolveValue(map, '--a')).toBe('calc(8px - 2px)');
  });

  it('follows nested fallbacks', () => {
    const map = tokens({ '--x': 'var(--a, var(--b))', '--b': '2px' });
    expect(resolveValue(map, '--x')).toBe('2px');
  });

  it('uses the fallback of an `initial` token', () => {
    const map = tokens({
      '--x': 'oklch(0.2 var(--c, 0.04) 1)',
      '--c': 'initial',
    });
    expect(resolveValue(map, '--x')).toBe('oklch(0.2 0.04 1)');
  });

  it('accepts an empty fallback', () => {
    expect(resolveText(tokens({}), 'var(--a,) blur(1px)').trim()).toBe(
      'blur(1px)',
    );
  });

  it.each([
    ['unknown name', tokens({}), '--x'],
    ['unknown reference', tokens({ '--x': 'var(--nope)' }), '--x'],
    ['bare initial', tokens({ '--x': 'initial' }), '--x'],
    ['cycle', tokens({ '--x': 'var(--y)', '--y': 'var(--x)' }), '--x'],
  ])('throws on %s', (_label, map, name) => {
    expect(() => resolveValue(map, name)).toThrow();
  });
});

describe('evalColor', () => {
  it('mixes with transparent into alpha', () => {
    const { rgb, a } = evalColor(
      'color-mix(in oklab, #ffffff 10%, transparent)',
    );
    expect(a).toBeCloseTo(0.1, 6);
    for (const channel of rgb) expect(channel).toBeCloseTo(1, 4);
  });

  it.each([
    ['#fff', [1, 1, 1], 1],
    ['#0000', [0, 0, 0], 0],
    ['#ff000080', [1, 0, 0], 128 / 255],
    ['rgba(5, 150, 105, 0.28)', [5 / 255, 150 / 255, 105 / 255], 0.28],
    ['rgb(34 197 94 / 50%)', [34 / 255, 197 / 255, 94 / 255], 0.5],
    ['black', [0, 0, 0], 1],
    ['transparent', [0, 0, 0], 0],
  ])('reads %s', (value, rgb, a) => {
    const got = evalColor(value);
    expect(got.a).toBeCloseTo(a, 5);
    got.rgb.forEach((v, i) => expect(v).toBeCloseTo(rgb[i], 5));
  });

  it('reads oklch with a percentage lightness and an alpha', () => {
    const plain = evalColor('oklch(0.606 0.25 292.717)');
    const percent = evalColor('oklch(60.6% 0.25 292.717 / 50%)');
    expect(percent.a).toBe(0.5);
    expect(percent.rgb).toEqual(plain.rgb);
  });

  it('mixes two opaque colours in oklab and in oklch', () => {
    // Half of white in OKLab is oklch(0.5 0 0), #636363.
    const mid = evalColor('color-mix(in oklab, black 50%, white)');
    for (const v of mid.rgb) expect(Math.round(v * 255)).toBe(99);
    const wrap = evalColor(
      'color-mix(in oklch, oklch(0.6 0.1 350), oklch(0.6 0.1 10))',
    );
    const zero = evalColor('oklch(0.6 0.1 0)');
    wrap.rgb.forEach((v, i) => expect(v).toBeCloseTo(zero.rgb[i], 5));
  });

  it('nests', () => {
    expect(
      evalColor(
        'color-mix(in oklab, color-mix(in oklab, #f00 50%, transparent) 50%, transparent)',
      ).a,
    ).toBeCloseTo(0.25, 6);
  });

  it('rejects what it cannot read', () => {
    expect(() => evalColor('rebeccapurple')).toThrow();
    expect(() => evalColor('var(--x)')).toThrow();
  });
});

describe('comparison', () => {
  const current = currentNeonTokens();
  const fixture = Object.fromEntries(
    ['--primary', '--brand-bg', '--radius'].map((name) => [
      name,
      resolveFrozen(current, name),
    ]),
  );

  it('accepts the unchanged map', () => {
    expect(tokenDrift(fixture, current)).toEqual([]);
  });

  it('reports a deleted token', () => {
    const copy = new Map(current);
    copy.delete('--radius');
    expect(tokenDrift(fixture, copy)).toEqual([
      expect.stringContaining('--radius'),
    ]);
  });

  it('reports a channel that moved by 2/255, alone and inside a gradient', () => {
    expect(sameValue('rgb(10 20 30)', 'rgb(11 20 30)')).toBe(true);
    expect(sameValue('rgb(10 20 30)', 'rgb(12 20 30)')).toBe(false);
    expect(
      sameValue(
        'linear-gradient(to right, rgb(10 20 30), white)',
        'linear-gradient(to right, rgb(10 20 32), white)',
      ),
    ).toBe(false);
    const { rgb } = evalColor(resolveValue(current, '--primary'));
    const [r, g, b] = rgb.map((v) => Math.round(v * 255));
    const copy = new Map(current).set('--primary', `rgb(${r - 2} ${g} ${b})`);
    expect(tokenDrift(fixture, copy).join('\n')).toContain('--primary');
  });

  it('reports a changed length, keyword or interpolation space', () => {
    expect(sameValue('0 4px  6px', '0 4px 6px')).toBe(true);
    expect(sameValue('0 4px 6px', '0 4px 7px')).toBe(false);
    expect(
      sameValue(
        'linear-gradient(to right in oklab, black, white)',
        'linear-gradient(to right, black, white)',
      ),
    ).toBe(false);
  });

  it('treats explicit end stops as the default', () => {
    expect(
      sameValue(
        'linear-gradient(to right in oklab, black 0%, transparent 50%, white 100%)',
        'linear-gradient(to right in oklab, #000, transparent, #fff)',
      ),
    ).toBe(true);
  });

  it('never changes a frozen entry, only adds', () => {
    expect(mergeFrozen({ '--b': '1' }, { '--b': '1', '--a': '2' })).toEqual({
      '--a': '2',
      '--b': '1',
    });
    expect(() => mergeFrozen({ '--b': '1' }, { '--b': '2' })).toThrow('--b');
    expect(mergeFrozen({ '--b': '1' }, {})).toEqual({ '--b': '1' });
  });
});

// Needs the base commit, which CI does not have.
describe.runIf(WRITE)('baseline from the base commit', () => {
  const base = WRITE ? baseNeonTokens() : new Map<string, string>();

  it('gives every new token a source', () => {
    expect(Object.keys(NEON_BASE_SOURCE).sort()).toEqual(
      Object.keys(NEON_BASE_EXPR).sort(),
    );
  });

  it.each(Object.entries(NEON_BASE_SOURCE))(
    '%s equals what the base commit paints',
    async (name, source) => {
      const expected = resolveFrozen(base, name);
      if ('none' in source) {
        expect(source.none.length).toBeGreaterThan(10);
        // A switched-off token must not hide a colour, shadow or gradient.
        expect(expected).not.toMatch(/gradient|oklch|color-mix/);
        return;
      }
      const raw =
        'classes' in source
          ? await compiledClassValue(source.classes, source.property, base)
          : resolveText(
              base,
              declarations(
                baseCss(),
                new RegExp(
                  `^${source.selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`,
                ),
              ).get(source.property) ?? '',
            );
      const painted = source.pick ? source.pick(raw) : raw;
      expect(painted, `${name} has no value at its source`).not.toBe('');
      expect(
        sameValue(expected, painted),
        `${name}: expected ${expected}, base paints ${painted}`,
      ).toBe(true);
    },
  );

  it('writes the fixture', () => {
    const computed = Object.fromEntries(
      [...base.keys()].map((name) => [name, resolveFrozen(base, name)]),
    );
    writeFileSync(
      FIXTURE,
      `${JSON.stringify(mergeFrozen(readFixture(), computed), null, 2)}\n`,
    );
  });
});

describe('neon', () => {
  it('fixture covers the new, renamed and kept tokens', () => {
    const names = Object.keys(readFixture());
    expect(names).toEqual(expect.arrayContaining(Object.keys(NEON_BASE_EXPR)));
    expect(names).toEqual(
      expect.arrayContaining(Object.values(RENAMED_BASE_TOKENS)),
    );
    for (const gone of [
      ...REMOVED_BASE_TOKENS,
      ...Object.keys(RENAMED_BASE_TOKENS),
    ])
      expect(names).not.toContain(gone);
    expect(names).toContain('--radiant');
  });

  it('resolves every token to its value before the theming refactor', () => {
    expect(tokenDrift(readFixture(), currentNeonTokens())).toEqual([]);
  });
});
