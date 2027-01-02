import { readdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

import ts from 'typescript';
import { describe, expect, it } from 'vitest';

import {
  contrast,
  oklabDistance,
  type Rgb,
  rgbToOklch,
} from '../../app/theme/color';
import {
  MIN_DISTANCE,
  MIN_STATE_CONTRAST,
  NEUTRAL_TOKENS,
  RECIPE_TOKENS,
  REQUIRED_TOKENS,
  TINTABLE_TOKENS,
} from '../../app/theme/contract';
import { ORG_VARIABLES } from '../../app/theme/orgTheme';
import {
  DEFAULT_THEME_ID,
  isThemeId,
  themeDef,
  THEMES,
} from '../../app/theme/registry';
import {
  colorsIn,
  domainTokens,
  evalColor,
  layerColors,
  paint,
  recipeTokens,
  resolveFrozen,
  resolveValue,
  themeFileTokens,
  themeTokens,
  type TokenMap,
} from './support/themeCss';

const APP_DIR = fileURLToPath(new URL('../../app/', import.meta.url));
const TAILWIND_THEME = createRequire(import.meta.url).resolve(
  'tailwindcss/theme.css',
);
const REGISTRY = 'theme/registry.ts';

// --- Reading the app --------------------------------------------------------

type Source = { file: string; text: string };

const appFiles = (readdirSync(APP_DIR, { recursive: true }) as string[]).map(
  (file) => file.replaceAll('\\', '/'),
);

const read = (file: string): Source => ({
  file,
  text: readFileSync(`${APP_DIR}${file}`, 'utf8'),
});

const stripComments = (css: string) => css.replace(/\/\*[\s\S]*?\*\//g, '');

const cssSources = appFiles
  .filter((file) => file.endsWith('.css'))
  .map(read)
  .map(({ file, text }) => ({ file, text: stripComments(text) }));

const tsSources = appFiles
  .filter(
    (file) =>
      /\.tsx?$/.test(file) &&
      !/(^|\/)__tests__\/|\.test\.|\.generated\.ts$/.test(file),
  )
  .map(read);

/** Text of every literal in a source, without comments, and its style keys. */
function literals(source: string): { texts: string[]; assigned: string[] } {
  const texts: string[] = [];
  const assigned: string[] = [];
  const visit = (node: ts.Node, isKey: boolean): void => {
    if (
      ts.isStringLiteralLike(node) ||
      ts.isTemplateHead(node) ||
      ts.isTemplateMiddleOrTemplateTail(node) ||
      ts.isJsxText(node)
    ) {
      texts.push(node.text);
      if (isKey && node.text.startsWith('--')) assigned.push(node.text);
    }
    ts.forEachChild(node, (child) =>
      visit(
        child,
        isKey || (ts.isPropertyAssignment(node) && child === node.name),
      ),
    );
  };
  visit(
    ts.createSourceFile('x.tsx', source, ts.ScriptTarget.Latest, false),
    false,
  );
  return { texts, assigned };
}

const tsLiterals = tsSources.map(({ file, text }) => ({
  file,
  ...(text.includes('--') ? literals(text) : { texts: [], assigned: [] }),
}));

/** `var(--x)` and the `utility-(--x)` shorthand; `bare` = without a fallback. */
function references(text: string): { name: string; bare: boolean }[] {
  return [
    ...text.matchAll(/\bvar\(\s*(--[\w-]+)[\s_]*([,)])/g),
    ...text.matchAll(/-\((?:[a-z-]+:)?(--[\w-]+)([,)])/g),
  ].map(([, name, end]) => ({ name, bare: end === ')' }));
}

const declared = (css: string) =>
  [...css.matchAll(/(?:^|[\s;{])(--[\w-]+)\s*:/g)].map(([, name]) => name);

const appCss =
  cssSources.find(({ file }) => file === 'app.css')?.text ??
  expect.unreachable('no app.css');
const THEME_BLOCK = /@theme inline\s*\{[^}]*\}/g;
const aliases = new Map(
  [...appCss.matchAll(THEME_BLOCK)].flatMap(([block]) =>
    [...block.matchAll(/(--color-[\w-]+):\s*var\((--[\w-]+)\)/g)].map(
      ([, alias, target]) => [alias, target] as const,
    ),
  ),
);

/** Everything in the app that holds custom property references. */
const referencing: { file: string; texts: string[] }[] = [
  ...cssSources.map(({ file, text }) => ({
    file,
    texts: [text.replace(THEME_BLOCK, '')],
  })),
  ...tsLiterals,
];

const aliasUses = (sources: typeof referencing) =>
  sources.flatMap(({ file, texts }) =>
    texts
      .flatMap(references)
      .filter(({ name }) => aliases.has(name))
      .map(({ name }) => `${file}: use var(${aliases.get(name)}), not ${name}`),
  );

// --- Theme rules ------------------------------------------------------------

/** Drawn on <Button>, whose hover colour shows under the hover image. */
const BUTTON_IMAGES = ['secondary', 'edit', 'highlight', 'error-action'].map(
  (name) => `--brand-${name}-bg`,
);

type State = { rest: string; state: string; under: readonly string[] };

const STATES: State[] = [
  { rest: '--brand-gradient', state: '--brand-gradient-hover', under: [] },
  ...BUTTON_IMAGES.map((rest) => ({
    rest,
    state: `${rest}-hover`,
    under: ['--control-hover-base'],
  })),
  {
    rest: '--brand-error-bg',
    state: '--brand-error-bg-hover',
    under: ['--control-hover-base'],
  },
  { rest: '--brand-close-bg', state: '--brand-close-bg-hover', under: [] },
  ...['hover', 'open', 'checked'].map((state) => ({
    rest: '--brand-control-bg',
    state: `--brand-control-bg-${state}`,
    under: [],
  })),
];

/** Backgrounds that carry a state or clipped text, so `none` would lose them. */
const PAINTED = [
  ...new Set(STATES.flatMap(({ rest, state }) => [rest, state])),
  '--radio-indicator-bg',
  '--brand-title-bg',
];

const SURFACES = [
  '--brand-bg',
  '--brand-success-bg',
  '--brand-destructive-bg',
  '--brand-warning-bg',
  '--brand-error-bg',
  '--brand-error-bg-hover',
  '--brand-hero-bg',
  '--brand-cta-bg',
  '--hero-blob-1',
  '--hero-blob-2',
];

/** What keeps a `gradient: false` theme from being flat with visible states. */
function flatProblems(tokens: TokenMap): string[] {
  const problems: string[] = [];
  const flat = (token: string) => {
    const colors = layerColors(tokens, { token });
    if (new Set(colors.map((c) => JSON.stringify(c))).size > 1)
      problems.push(`${token} is not one colour`);
    return colors.length;
  };
  for (const token of SURFACES) flat(token);
  for (const token of PAINTED)
    if (flat(token) === 0) problems.push(`${token} paints nothing`);
  const onCard = (...above: string[]): Rgb =>
    paint(
      tokens,
      ['--card', ...above].map((token) => ({ token })),
    )[0].rgb;
  for (const { rest, state, under } of STATES) {
    const change = contrast(onCard(rest), onCard(...under, state));
    if (change < MIN_STATE_CONTRAST - 1e-9)
      problems.push(`${state} is ${change.toFixed(3)}:1 from ${rest}`);
  }
  return problems;
}

/** `none` in a list of shadows drops the whole box-shadow. */
const absentShadows = (tokens: TokenMap): string[] =>
  [
    '--card-edge',
    '--card-shadow',
    '--card-shadow-hover',
    '--card-shadow-active',
    '--button-highlight',
    '--button-highlight-tint',
  ].filter((token) => /\bnone\b/.test(resolveValue(tokens, token)));

const BLACK: Rgb = [0, 0, 0];
const WHITE: Rgb = [1, 1, 1];

/** Shadows made for a white label, left under a dark one. */
function darkLabelShadows(tokens: TokenMap): string[] {
  const isDark = (rgb: Rgb) => contrast(rgb, WHITE) > contrast(rgb, BLACK);
  const label = evalColor(resolveValue(tokens, '--primary-fill-foreground'));
  if (!isDark(label.rgb)) return [];
  return [
    '--label-shadow',
    '--label-shadow-soft',
    '--icon-shadow',
    '--icon-shadow-soft',
  ].filter((token) =>
    colorsIn(resolveValue(tokens, token)).some(
      ({ rgb, a }) => a > 0 && isDark(rgb),
    ),
  );
}

function linkCueProblem(tokens: TokenMap): string | null {
  const [primary, foreground] = ['--primary', '--foreground'].map(
    (token) => evalColor(resolveValue(tokens, token)).rgb,
  );
  const near = oklabDistance(primary, foreground) < MIN_DISTANCE;
  return near && tokens.get('--link-cue') !== 'underline'
    ? '--link-cue must be underline: primary looks like body text'
    : null;
}

/** Above it, a theme gave the token a brand colour. */
const MAX_NEUTRAL_CHROMA = 0.06;

// --- Registry and files -----------------------------------------------------

describe('registry', () => {
  it('has a file for every entry and an entry for every file', () => {
    const files = appFiles
      .filter((file) => /^styles\/themes\/[^/]+\.css$/.test(file))
      .map((file) => file.slice('styles/themes/'.length, -'.css'.length));
    expect(files.sort()).toEqual(THEMES.map(({ id }) => id as string).sort());
  });

  it('knows its ids', () => {
    expect(isThemeId(DEFAULT_THEME_ID)).toBe(true);
    for (const value of ['nope', '', null, undefined, 1])
      expect(isThemeId(value)).toBe(false);
    expect(themeDef(DEFAULT_THEME_ID).id).toBe(DEFAULT_THEME_ID);
  });

  it('is the only file that names the default', () => {
    const literal = new RegExp(`(['"\`])${DEFAULT_THEME_ID}\\1`);
    const selector = new RegExp(`\\[data-theme[^\\]]*${DEFAULT_THEME_ID}`);
    const offenders = [
      ...tsSources.filter(
        ({ file, text }) => file !== REGISTRY && literal.test(text),
      ),
      ...cssSources.filter(
        ({ file, text }) =>
          file !== `styles/themes/${DEFAULT_THEME_ID}.css` &&
          selector.test(text),
      ),
    ].map(({ file }) => file);
    expect(offenders).toEqual([]);
  });
});

it('recipes define exactly the tokens a theme may leave out', () => {
  expect([...recipeTokens().keys()].sort()).toEqual(
    [...RECIPE_TOKENS, '--surface-hue', '--surface-chroma'].sort(),
  );
});

describe.each(THEMES.map(({ id }) => id))('%s', (id) => {
  const own = themeFileTokens(id);
  const tokens = themeTokens(id);

  it('defines every required token', () => {
    const missing = REQUIRED_TOKENS.filter(
      (token) =>
        !own.has(token) &&
        !(RECIPE_TOKENS.includes(token) && recipeTokens().has(token)),
    );
    expect(missing).toEqual([]);
  });

  it('declares no unknown token', () => {
    const unknown = [...own.keys()].filter(
      (token) => !REQUIRED_TOKENS.includes(token) && !domainTokens().has(token),
    );
    expect(unknown).toEqual([]);
  });

  it('resolves without unresolved var()', () => {
    for (const token of tokens.keys())
      expect(resolveFrozen(tokens, token), token).not.toContain('var(');
  });

  it('tints every surface through --surface-hue and --surface-chroma', () => {
    const tinted = themeTokens(id, {
      '--surface-hue': '123',
      '--surface-chroma': '0.0321',
    });
    for (const token of TINTABLE_TOKENS)
      expect(resolveValue(tinted, token), token).toMatch(
        /^oklch\(\s*[\d.]+ 0\.0321 123\s*\)$/,
      );
  });

  it('leaves no neutral in its own hue under a tint', () => {
    const tinted = themeTokens(id, {
      '--surface-hue': '123',
      '--surface-chroma': '0.0321',
    });
    const stale = NEUTRAL_TOKENS.filter((token) => {
      const { rgb, a } = evalColor(resolveValue(tokens, token));
      const { l, c } = rgbToOklch(rgb);
      const whiteOrFilm = c < 0.001 && (a < 1 || l > 0.999);
      return (
        c <= MAX_NEUTRAL_CHROMA &&
        !whiteOrFilm &&
        !resolveValue(tinted, token).includes(' 0.0321 123')
      );
    });
    expect(stale).toEqual([]);
  });

  it('has the surfaces its registry entry names', () => {
    const { textSurface, tintSurface } = themeDef(id);
    const channels = (token: string) =>
      /^oklch\(\s*([\d.]+) ([\d.]+) ([\d.]+)\s*\)$/
        .exec(resolveValue(tokens, token))
        ?.slice(1)
        .map(Number);
    expect(channels('--base-200')).toEqual([...textSurface]);
    expect(channels('--base-300')).toEqual([...tintSurface]);
  });

  it('has the colours its registry entry names', () => {
    for (const [name, [l, c, h]] of Object.entries(themeDef(id).colors))
      expect(resolveValue(tokens, `--${name}`), name).toBe(
        `oklch(${l} ${c} ${h})`,
      );
  });

  // A nested theme would otherwise show the organization of the page around it.
  it('resets every variable an organization can set', () => {
    const inherited = ORG_VARIABLES.filter(
      (token) => !own.has(token) && !recipeTokens().has(token),
    );
    expect(inherited).toEqual([]);
  });

  it.runIf(!themeDef(id).gradient)(
    'is flat, and shows every control state',
    () => {
      expect(flatProblems(tokens)).toEqual([]);
    },
  );

  it('writes an absent shadow as a transparent one', () => {
    expect(absentShadows(tokens)).toEqual([]);
  });

  it('has no dark shadow under a dark label', () => {
    expect(darkLabelShadows(tokens)).toEqual([]);
  });

  it('underlines links when primary looks like body text', () => {
    expect(linkCueProblem(tokens)).toBeNull();
  });
});

// --- The rules themselves ---------------------------------------------------

describe('flat theme rule', () => {
  const solid = (color: string) => `linear-gradient(${color}, ${color})`;
  const grey = (level: number) => `rgb(${level} ${level} ${level})`;
  // On grey(40), grey(47) is the first step past 1.1:1.
  const made = (state: string, changes: Record<string, string> = {}) =>
    new Map(
      Object.entries({
        '--card': '#000000',
        '--control-hover-base': 'transparent',
        ...Object.fromEntries(SURFACES.map((token) => [token, 'none'])),
        ...Object.fromEntries(PAINTED.map((token) => [token, solid(grey(40))])),
        ...Object.fromEntries(
          STATES.map(({ state: token }) => [token, solid(state)]),
        ),
        ...changes,
      }),
    );

  it('accepts one colour per background and a 1.1:1 change', () => {
    expect(flatProblems(made(grey(47)))).toEqual([]);
  });

  it.each([
    ['equal', grey(40)],
    ['1/255 apart', grey(41)],
    ['just under the limit', grey(44)],
  ])('rejects states that are %s', (_label, state) => {
    expect(flatProblems(made(state))).toHaveLength(STATES.length);
  });

  it('sees a state hidden by an opaque hover base', () => {
    const rest = 'color-mix(in oklab, #ffffff 20%, transparent)';
    const changes = Object.fromEntries(
      STATES.map(({ rest: token }) => [token, solid(rest)]),
    );
    expect(flatProblems(made(rest, changes))).toHaveLength(STATES.length);
    const based = flatProblems(
      made(rest, { ...changes, '--control-hover-base': grey(90) }),
    );
    expect(based).toHaveLength(
      STATES.filter(({ under }) => under.length === 0).length,
    );
  });

  it('rejects a gradient and an absent control background', () => {
    expect(
      flatProblems(
        made(grey(47), {
          '--brand-hero-bg': 'linear-gradient(#000000, #ffffff)',
          '--radio-indicator-bg': 'none',
        }),
      ),
    ).toEqual([
      '--brand-hero-bg is not one colour',
      '--radio-indicator-bg paints nothing',
    ]);
  });
});

it('dark label rule looks at the label and at visible dark shadows', () => {
  const made = (label: string, shadow: string) =>
    new Map([
      ['--primary-fill-foreground', label],
      ['--label-shadow', shadow],
      ['--label-shadow-soft', '0 0 0 transparent'],
      ['--icon-shadow', '0 0 0 transparent'],
      ['--icon-shadow-soft', '0 0 0 transparent'],
    ]);
  const stroke = '0 1px 0 rgba(0, 0, 0, 0.85), 0 0 10px #ffffff';
  expect(darkLabelShadows(made('#111111', stroke))).toEqual(['--label-shadow']);
  expect(darkLabelShadows(made('#ffffff', stroke))).toEqual([]);
  expect(darkLabelShadows(made('#111111', '0 0 4px #ffffff'))).toEqual([]);
  expect(darkLabelShadows(made('#111111', 'none'))).toEqual([]);
});

it('link cue rule compares primary with the foreground', () => {
  const made = (primary: string, cue: string) =>
    new Map([
      ['--foreground', '#fafafa'],
      ['--primary', primary],
      ['--link-cue', cue],
    ]);
  expect(linkCueProblem(made('#eeeeee', 'none'))).toMatch(/underline/);
  expect(linkCueProblem(made('#eeeeee', 'underline'))).toBeNull();
  expect(linkCueProblem(made('#c08040', 'none'))).toBeNull();
});

// --- Custom properties in use -----------------------------------------------

it('no custom property is named after a hue', () => {
  const named = cssSources.flatMap(({ file, text }) =>
    [...text.matchAll(/--[\w-]*(?:violet|cyan|sky)[\w-]*/g)].map(
      ([name]) => `${file}: ${name}`,
    ),
  );
  expect(named).toEqual([]);
});

describe('references', () => {
  it('reads var(), the shorthand and fallbacks', () => {
    expect(
      references(
        'p-(--a) bg-(color:--b) h-[calc(var(--c)_-_1px)] var(--d, 1px) w-(--e,2px)',
      ),
    ).toEqual([
      { name: '--c', bare: true },
      { name: '--d', bare: false },
      { name: '--a', bare: true },
      { name: '--b', bare: true },
      { name: '--e', bare: false },
    ]);
  });

  it('reads literals and style keys, not comments', () => {
    const { texts, assigned } = literals(`
      // var(--comment)
      const a = \`x \${b} var(--tail)\`;
      const s = { '--key': 1, ['--computed' as string]: '--value' };
    `);
    expect(texts.join(' ')).toContain('var(--tail)');
    expect(texts.join(' ')).not.toContain('--comment');
    expect(assigned).toEqual(['--key', '--computed']);
  });

  it('reports a @theme alias', () => {
    expect(aliases.get('--color-primary')).toBe('--primary');
    expect(
      aliasUses([
        {
          file: 'x',
          texts: ['bg-(--color-primary) var(--color-red-400)'],
        },
      ]),
    ).toEqual(['x: use var(--primary), not --color-primary']);
  });
});

// An alias resolves on :root, so it ignores a nested data-theme.
it('nothing reads a token through its --color- alias', () => {
  expect(aliasUses(referencing)).toEqual([]);
});

// Registered by Tailwind's compiler, not in its theme.css.
const TAILWIND_SHADOW_VARS = [
  '--tw-shadow',
  '--tw-inset-shadow',
  '--tw-ring-shadow',
  '--tw-inset-ring-shadow',
  '--tw-ring-offset-shadow',
];

it('every var() without a fallback is declared', () => {
  const known = new Set([
    ...REQUIRED_TOKENS,
    ...domainTokens().keys(),
    ...recipeTokens().keys(),
    ...declared(appCss),
    ...declared(stripComments(readFileSync(TAILWIND_THEME, 'utf8'))),
    ...TAILWIND_SHADOW_VARS,
    ...tsLiterals.flatMap(({ texts, assigned }) => [
      ...assigned,
      ...texts.flatMap((text) =>
        [...text.matchAll(/\[(--[\w-]+):/g)].map(([, name]) => name),
      ),
    ]),
  ]);
  const unknown = [
    ...cssSources.map(({ file, text }) => ({ file, texts: [text] })),
    ...tsLiterals,
  ].flatMap(({ file, texts }) =>
    texts
      .flatMap(references)
      .filter(
        ({ name, bare }) =>
          bare && !known.has(name) && !name.startsWith('--radix-'),
      )
      .map(({ name }) => `${file}: ${name}`),
  );
  expect(unknown).toEqual([]);
});
