import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { beforeAll, describe, expect, it } from 'vitest';

import { appSources, classStrings, splitClass } from './support/classStrings';
import { colorsIn, parseRules, splitTop } from './support/themeCss';

const APP_DIR = fileURLToPath(new URL('../../app/', import.meta.url));

type Source = { file: string; css: string };

const sources: Source[] = (
  readdirSync(APP_DIR, { recursive: true }) as string[]
)
  .map((file) => file.replaceAll('\\', '/'))
  .filter((file) => file.endsWith('.css'))
  .map((file) => ({ file, css: readFileSync(`${APP_DIR}${file}`, 'utf8') }));

const holdsValues = (file: string) =>
  file.startsWith('styles/themes/') || file === 'styles/domain.css';

// --- Rules ------------------------------------------------------------------

const COLOR_FUNCTION =
  /(?<![-\w])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\((?:[^()]|\([^()]*\))*\)/gi;
const HEX = /#[0-9a-f]{3,8}\b/gi;
const NAMED =
  /(?<![-\w])(?:aqua|blue|brown|crimson|cyan|fuchsia|gold|gr[ae]y|green|indigo|lime|magenta|maroon|navy|olive|orange|pink|purple|red|salmon|silver|sky|slate|tan|teal|tomato|turquoise|violet|yellow|(?:dark|light|medium|deep|hot|pale)[a-z]+)(?![-\w(])/gi;

/** Black or white at any opacity: shades every theme alike. */
function isNeutral(color: string): boolean {
  try {
    const colors = colorsIn(color);
    return (
      colors.length === 1 &&
      [0, 1].some((end) => colors[0].rgb.every((v) => Math.abs(v - end) < 1e-3))
    );
  } catch {
    return false;
  }
}

function colorLiterals({ file, css }: Source): string[] {
  return parseRules(css).flatMap(({ path, declarations }) =>
    declarations.flatMap(([name, raw]) => {
      const value = raw.replace(/"[^"]*"|'[^']*'/g, '');
      return [
        ...(value.match(COLOR_FUNCTION) ?? []),
        ...(value.match(HEX) ?? []),
        ...(value.match(NAMED) ?? []),
      ]
        .filter((color) => !isNeutral(color))
        .map((color) => `${file} ${path.join(' ')}: ${name} uses ${color}`);
    }),
  );
}

const wrapsVar = ({ file, css }: Source): string[] =>
  [
    ...css
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .matchAll(/\b(?:hsla?|rgba?)\(\s*var\(--[^)]*\)?/g),
  ].map(([text]) => `${file}: ${text}`);

/** Bare classes styled outside any layer, where they beat every utility. */
function unlayeredClasses({ file, css }: Source): [string, string][] {
  return parseRules(css)
    .filter(({ path }) => !path.some((p) => /^@(?!media|supports)/.test(p)))
    .flatMap(({ path }) => splitTop(path[path.length - 1], ','))
    .flatMap((selector) => {
      const name = /^\.((?:[\w-]|\\.)+)$/.exec(selector)?.[1];
      return name
        ? [[name.replace(/\\(.)/g, '$1'), file] as [string, string]]
        : [];
    });
}

let themeUtilities: (classes: string[]) => Set<string>;

beforeAll(async () => {
  // Loaded here because it registers Node module hooks on import.
  const { compile } = await import('@tailwindcss/node');
  const appCss = sources.find(({ file }) => file === 'app.css')!.css;
  const compiler = await compile(appCss, {
    base: APP_DIR,
    onDependency: () => {},
  });
  themeUtilities = (classes) =>
    new Set(
      parseRules(compiler.build(classes)).flatMap(({ path, declarations }) => {
        if (path[0] !== '@layer utilities') return [];
        const name = path[1]?.replace(/\\(.)/g, '$1').slice(1);
        const readsToken = declarations.some(([, value]) =>
          /var\(--(?!tw-)/.test(value),
        );
        return name && readsToken ? [name] : [];
      }),
    );
});

function shadowedUtilities(all: Source[]): string[] {
  const classes = all.flatMap(unlayeredClasses);
  const generated = themeUtilities([...new Set(classes.map(([name]) => name))]);
  return classes
    .filter(([name]) => generated.has(name))
    .map(([name, file]) => `${file}: .${name}`);
}

// --- Links shown by the primary colour alone --------------------------------

const CUE = '[text-decoration-line:var(--link-cue)]';
const PRIMARY = /^text-primary(\/\d+)?$/;
const STATE = /(?:hover|focus|active)[a-z-]*(?:\/[\w-]+)?:$/;

/**
 * Text that only turns primary, without `--link-cue` in the same state. A row
 * named `group/x` may put the cue on its text with `group-hover/x:`.
 */
function missingCues(source: string): string[] {
  if (!source.includes('text-primary')) return [];
  return classStrings(source).flatMap(({ classes, own, conditional }) => {
    const names = classes.split(/\s+/).map(splitClass);
    const cued = (variant: string) =>
      names.some(
        (n) => n.utility === CUE && (n.variant === '' || n.variant === variant),
      );
    const group = /(?:^|\s)group(\/[\w-]+)/.exec(classes)?.[1];
    const inGroup = group && source.includes(`group-hover${group}:${CUE}`);
    const rest = (text: string) =>
      text.split(/\s+/).some((name) => PRIMARY.test(name));

    const onHover = names.some(
      ({ variant, utility }) =>
        PRIMARY.test(utility) &&
        STATE.test(variant) &&
        !cued(variant) &&
        !(variant === 'hover:' && inGroup),
    );
    const underlined = names.some(
      ({ variant, utility }) => variant === 'hover:' && utility === 'underline',
    );
    const link = rest(classes) && underlined && !cued('');
    const branch =
      conditional && rest(own) && !/(?:^|\s)(?:bg|border)-/.test(own);
    return onHover || link || (branch && !cued('')) ? [classes] : [];
  });
}

const CUE_EXCEPTIONS: { file: string; reason: string }[] = [
  {
    file: 'components/bracket/modals/LinkSteamMatchModal.tsx',
    reason: 'the header behind the day is tinted separately',
  },
  {
    file: 'components/events/EventSignupModal/RankStatusRadioGroup.tsx',
    reason: 'icon only; the selected card has a ring',
  },
  {
    file: 'components/tournament/card/TournamentCard.tsx',
    reason: 'icon only',
  },
];

// --- The app's CSS ----------------------------------------------------------

it('colours live in the theme files and domain.css', () => {
  expect(
    sources.filter(({ file }) => !holdsValues(file)).flatMap(colorLiterals),
  ).toEqual([]);
});

it('no rgb() or hsl() wraps a variable', () => {
  expect(sources.flatMap(wrapsVar)).toEqual([]);
});

it('no unlayered rule redefines a class of a theme token', () => {
  expect(shadowedUtilities(sources)).toEqual([]);
});

it('text that only turns primary carries the link cue', () => {
  const missing = appSources().flatMap(({ file, source }) =>
    missingCues(source).map((classes) => ({ file, classes })),
  );
  const excepted = CUE_EXCEPTIONS.map(({ file }) => file);
  expect(missing.filter(({ file }) => !excepted.includes(file))).toEqual([]);
  expect([...new Set(missing.map(({ file }) => file))].sort()).toEqual(
    excepted,
  );
});

// --- The rules themselves ---------------------------------------------------

describe('rules', () => {
  const css = (text: string): Source => ({ file: 'x.css', css: text });

  it.each([
    'color: #7c3aed',
    'box-shadow: 0 0 0 1px oklch(0.702 0.183 293 / 10%)',
    'background: linear-gradient(red, transparent)',
    'color: hsl(10 20% 30%)',
    'color: rgb(1 2 3)',
    'color: #ff0000',
    'color: lightblue',
  ])('reports %s', (declaration) => {
    expect(colorLiterals(css(`.a { ${declaration}; }`))).toHaveLength(1);
  });

  it.each([
    'color: var(--color-red-400)',
    'box-shadow: 0 1px 2px rgba(0, 0, 0, 0.4), 0 0 #0000',
    'color: #fff',
    'mask: linear-gradient(transparent, black)',
    'color: color-mix(in oklab, var(--primary) 10%, transparent)',
    'content: "red"',
  ])('allows %s', (declaration) => {
    expect(colorLiterals(css(`.a { ${declaration}; }`))).toEqual([]);
  });

  it('reports a wrapped variable, not a mentioned one', () => {
    expect(
      wrapsVar(css('/* hsl(var(--a)) */ .a { color: hsl(var(--b) / 50%) }')),
    ).toEqual(['x.css: hsl(var(--b)']);
  });

  it('reports token classes outside a layer only', () => {
    expect(
      shadowedUtilities([
        css(`
          .bg-primary { color: inherit; }
          @media (min-width: 1px) { .rounded-lg, .other { margin: 0; } }
          @layer base { .bg-card { margin: 0; } }
          .flex, .bg-muted:hover { margin: 0; }
        `),
      ]),
    ).toEqual(['x.css: .bg-primary', 'x.css: .rounded-lg']);
  });

  it.each([
    `'p-2 hover:text-primary'`,
    `'group-hover/row:text-primary'`,
    `'text-primary hover:underline'`,
    `'text-primary hover:underline hover:${CUE}'`,
    `cn('p-2', on ? 'text-primary' : 'text-foreground')`,
    `cn('p-2', on && 'text-primary')`,
    "`p-2 ${on ? 'text-primary font-medium' : ''}`",
    `'group/name hover:text-primary'`,
  ])('reports %s', (source) => {
    expect(missingCues(source)).toHaveLength(1);
  });

  it.each([
    `'text-primary'`,
    `'hover:text-primary hover:${CUE}'`,
    `'hover:text-primary/80 ${CUE}'`,
    `'text-primary ${CUE} hover:underline'`,
    `cn(on ? 'text-primary ${CUE}' : 'p-2')`,
    `cn(on ? 'bg-primary/20 text-primary' : 'p-2')`,
    `'hover:text-primary-foreground'`,
    `['group/name hover:text-primary', 'group-hover/name:${CUE}']`,
  ])('allows %s', (source) => {
    expect(missingCues(source)).toEqual([]);
  });
});
