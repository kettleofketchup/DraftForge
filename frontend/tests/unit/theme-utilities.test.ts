import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { beforeAll, describe, expect, it } from 'vitest';

import { parseRules, splitTop } from './support/themeCss';

const APP_DIR = fileURLToPath(new URL('../../app/', import.meta.url));
const APP_CSS = readFileSync(`${APP_DIR}app.css`, 'utf8');

/** What Tailwind registers with `@property` for a composed `box-shadow`. */
const TAILWIND_SHADOW_VARS = [
  '--tw-inset-shadow',
  '--tw-inset-ring-shadow',
  '--tw-ring-offset-shadow',
  '--tw-ring-shadow',
  '--tw-shadow',
];
const COMPOSED = TAILWIND_SHADOW_VARS.map((name) => `var(${name})`).join(', ');

let compile: (typeof import('@tailwindcss/node'))['compile'];

beforeAll(async () => {
  // Loaded here because it registers Node module hooks on import.
  ({ compile } = await import('@tailwindcss/node'));
});

async function build(classes: string): Promise<string> {
  const compiler = await compile(APP_CSS, {
    base: APP_DIR,
    onDependency: () => {},
  });
  return compiler.build(classes.split(' '));
}

/** Declarations of `className`'s own rule; `suffix` picks a nested one. */
async function utility(
  className: string,
  suffix?: string,
): Promise<Record<string, string>> {
  const found: Record<string, string> = {};
  for (const { path, declarations } of parseRules(await build(className))) {
    const at = path.findIndex(
      (p) => p.replace(/\\(.)/g, '$1') === `.${className}`,
    );
    if (at < 0) continue;
    const nested = path.slice(at + 1).filter((p) => !p.startsWith('@'));
    if (nested.join(' ') !== (suffix ?? '')) continue;
    for (const [name, value] of declarations)
      found[name] = value.replace(/\s+/g, ' ');
  }
  expect(found, `${className} compiles to nothing`).not.toEqual({});
  return found;
}

describe('shape', () => {
  it.each([
    ['rounded', 'var(--control-radius)'],
    ['rounded-sm', 'min(6px, max(0px, calc(var(--radius) - 4px)))'],
    ['rounded-md', 'max(0px, calc(var(--radius) - 2px))'],
    ['rounded-lg', 'var(--radius)'],
    ['rounded-xl', 'var(--panel-radius)'],
    ['rounded-card', 'var(--card-radius)'],
    ['rounded-button', 'var(--button-radius)'],
    ['rounded-section', 'var(--section-radius)'],
  ])('%s is %s', async (className, radius) => {
    expect(await utility(className)).toEqual({ 'border-radius': radius });
  });
});

it('a hovered button without a measured radius follows the theme', async () => {
  const after = await utility(
    'btn-surface',
    "&:hover:not(:disabled, [aria-disabled='true'], [data-disabled]) &::after",
  );
  expect(after['border-radius']).toContain('var(--button-radius)');
});

describe('type', () => {
  it.each([
    ['font-sans', 'var(--body-font)'],
    ['font-heading', 'var(--heading-font)'],
  ])('%s is %s', async (className, family) => {
    expect(await utility(className)).toMatchObject({ 'font-family': family });
  });

  it('gives headings and title slots the heading face and weights', async () => {
    const css = await build('font-semibold');
    const rule = parseRules(css).find(({ path }) =>
      splitTop(path[path.length - 1], ',').includes(
        "[data-slot='dialog-title']",
      ),
    );
    expect(rule?.path[0]).toBe('@layer base');
    expect(splitTop(rule?.path[1] ?? '', ',').sort()).toEqual(
      [
        ...[1, 2, 3, 4, 5, 6].map((level) => `h${level}`),
        ...['card', 'dialog', 'alert-dialog', 'sheet'].map(
          (slot) => `[data-slot='${slot}-title']`,
        ),
      ].sort(),
    );
    expect(Object.fromEntries(rule?.declarations ?? [])).toEqual({
      '--font-weight-medium': 'var(--heading-weight-medium)',
      '--font-weight-semibold': 'var(--heading-weight-semibold)',
      '--font-weight-bold': 'var(--heading-weight-bold)',
      '--tracking-tight': 'var(--heading-tracking-tight)',
      'font-family': 'var(--heading-font)',
      'font-size-adjust': 'var(--heading-size-adjust)',
      'letter-spacing': 'var(--heading-tracking)',
    });
    expect(css).toContain('font-weight: var(--font-weight-semibold)');
  });
});

describe('depth', () => {
  it.each(['xs', 'sm', 'md', 'lg', 'xl', '2xl', 'brand-glow'])(
    'shadow-%s scales with --elevation and keeps its tint hook',
    async (size) => {
      const { '--tw-shadow': shadow } = await utility(`shadow-${size}`);
      expect(shadow).toContain('var(--elevation)');
      for (const layer of splitTop(shadow, ','))
        expect(layer).toMatch(/ var\(--tw-shadow-color, rgba?\([^()]*\)\)$/);
      for (const length of shadow.match(/-?\d+px(?! \* var\(--elevation\))/g) ??
        [])
        expect.unreachable(`${length} ignores --elevation`);
    },
  );

  it('card-edge composes with shadows and rings', async () => {
    expect(await utility('card-edge')).toEqual({
      '--tw-inset-shadow': 'var(--card-edge)',
      'box-shadow': COMPOSED,
    });
    const css = await build('card-edge shadow-lg ring-1');
    for (const name of TAILWIND_SHADOW_VARS)
      expect(css).toContain(`@property ${name} {`);
  });

  it('shadow-elevated and shadow-hover compose instead of replacing', async () => {
    const elevated = await utility('shadow-elevated');
    expect(elevated['box-shadow']).toBe(COMPOSED);
    expect(elevated['--tw-shadow']).toContain('var(--elevation)');
    expect(elevated['--tw-shadow']).toContain('0 0 0 1px var(--elevated-ring)');
    const hover = await utility('shadow-hover', '&:hover');
    expect(hover['box-shadow']).toBe(COMPOSED);
    expect(hover['--tw-shadow']).toContain('var(--elevation)');
    expect(hover['--tw-shadow']).toContain('var(--glow-primary)');
  });

  it('card-3d reads its tokens in every state, edge first', async () => {
    const rules = parseRules(APP_CSS);
    const own = (selector: string) =>
      Object.fromEntries(
        rules.find(({ path }) => path.join() === selector)?.declarations ?? [],
      );
    expect(own('.card-3d')).toMatchObject({
      'border-bottom': 'var(--card-lip) solid rgba(0, 0, 0, 0.3)',
      'box-shadow': 'var(--card-edge), var(--card-shadow)',
    });
    expect(own('.card-3d:hover')).toEqual({
      transform: 'translateY(var(--card-lift))',
      'box-shadow': 'var(--card-edge), var(--card-shadow-hover)',
    });
    expect(own('.card-3d:active')).toEqual({
      transform: 'translateY(1px)',
      'border-bottom-width': 'calc(var(--card-lip) / 2)',
      'box-shadow': 'var(--card-edge), var(--card-shadow-active)',
    });
  });
});

describe('control backgrounds', () => {
  const HOVER_BASE = 'var(--control-hover-base)';

  it.each([
    ['bg-brand-secondary', '--brand-secondary-bg', 'transparent'],
    ['bg-brand-secondary-hover', '--brand-secondary-bg-hover', HOVER_BASE],
    ['bg-brand-edit', '--brand-edit-bg', 'transparent'],
    ['bg-brand-edit-hover', '--brand-edit-bg-hover', HOVER_BASE],
    ['bg-brand-highlight', '--brand-highlight-bg', 'transparent'],
    ['bg-brand-highlight-hover', '--brand-highlight-bg-hover', HOVER_BASE],
    ['bg-brand-error-action', '--brand-error-action-bg', 'transparent'],
    [
      'bg-brand-error-action-hover',
      '--brand-error-action-bg-hover',
      HOVER_BASE,
    ],
    ['bg-brand-error', '--brand-error-bg', 'transparent'],
    ['bg-brand-error-hover', '--brand-error-bg-hover', HOVER_BASE],
    ['bg-brand-control', '--brand-control-bg', 'transparent'],
    ['bg-brand-control-hover', '--brand-control-bg-hover', 'transparent'],
    ['bg-brand-control-open', '--brand-control-bg-open', 'transparent'],
    ['bg-brand-control-checked', '--brand-control-bg-checked', 'transparent'],
    ['bg-brand-close', '--brand-close-bg', 'transparent'],
    ['bg-brand-close-hover', '--brand-close-bg-hover', 'transparent'],
    ['bg-radio-indicator', '--radio-indicator-bg', 'transparent'],
  ])('%s paints %s', async (className, token, base) => {
    expect(await utility(className)).toEqual({
      '--control-image': `var(${token})`,
      'background-color': base,
      'background-image': 'var(--control-image)',
    });
  });

  it('bg-disabled keeps the image of the control', async () => {
    expect(await utility('bg-disabled')).toEqual({
      'background-color': 'var(--disabled-bg)',
      'background-image': 'var(--disabled-image, var(--control-image, none))',
    });
  });

  it('--control-image does not reach nested controls', () => {
    const rule = parseRules(APP_CSS).find(
      ({ path }) => path.join() === '@property --control-image',
    );
    expect(Object.fromEntries(rule?.declarations ?? [])).toEqual({
      syntax: "'*'",
      inherits: 'false',
    });
  });

  it('brand-title clips its background to the text', async () => {
    expect(await utility('brand-title')).toEqual({
      'background-image': 'var(--brand-title-bg)',
      'background-clip': 'text',
      color: 'transparent',
    });
  });

  it('the hover filter is a token', async () => {
    expect(
      await utility(
        'hover:[filter:var(--primary-fill-hover-filter)]',
        '&:hover',
      ),
    ).toEqual({ filter: 'var(--primary-fill-hover-filter)' });
  });

  it('shadow-brand-lift flattens, and its glow takes a tint', async () => {
    const { '--tw-shadow': shadow } = await utility('shadow-brand-lift');
    expect(splitTop(shadow, ',')).toEqual([
      '0 calc(8px * var(--elevation)) calc(20px * var(--elevation)) calc(-8px * var(--elevation)) var(--tw-shadow-color, var(--glow-primary))',
      'var(--button-highlight)',
    ]);
  });
});

describe('fields and focus', () => {
  it.each([
    ['border-field', 'border-color', 'var(--field-border)'],
    ['border-field-quiet', 'border-color', 'var(--field-border-quiet)'],
    ['ring-focus-halo', '--tw-ring-color', 'var(--focus-halo)'],
    ['outline-focus-halo', 'outline-color', 'var(--focus-halo)'],
  ])('%s sets %s', async (className, property, value) => {
    expect(await utility(className)).toEqual({ [property]: value });
  });
});
