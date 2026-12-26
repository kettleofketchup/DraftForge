import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import {
  blend,
  contrast,
  oklchToRgbClipped,
  parseHex,
  rgbToOklch,
  type Rgb,
} from '../../../app/theme/color';
import type { ContrastPair, Layer } from '../../../app/theme/contract';
import type { ThemeId } from '../../../app/theme/registry';
import {
  NEON_BASE_EXPR,
  REMOVED_BASE_TOKENS,
  RENAMED_BASE_TOKENS,
} from './neonBase';

export type TokenMap = ReadonlyMap<string, string>;
export type Rgba = { rgb: Rgb; a: number };

const APP_DIR = fileURLToPath(new URL('../../../app/', import.meta.url));
const BASE_COMMIT = '04f6007a1';

// --- CSS text ---------------------------------------------------------------

export type Rule = { path: string[]; declarations: [string, string][] };

/** Index just past the string or comment starting at `i`, or `i` itself. */
function skipOpaque(css: string, i: number): number {
  if (css.startsWith('/*', i)) {
    const end = css.indexOf('*/', i + 2);
    return end < 0 ? css.length : end + 2;
  }
  if (css[i] !== '"' && css[i] !== "'") return i;
  let end = i + 1;
  while (end < css.length && css[end] !== css[i])
    end += css[end] === '\\' ? 2 : 1;
  return end + 1;
}

/** Flat list of rules in source order; `path` is every enclosing prelude. */
export function parseRules(css: string): Rule[] {
  const rules: Rule[] = [];
  const root: Rule = { path: [], declarations: [] };
  const stack = [root];
  let text = '';
  let parens = 0;
  const flush = () => {
    const statement = text.trim();
    text = '';
    const colon = statement.indexOf(':');
    if (colon < 1 || statement.startsWith('@')) return;
    stack[stack.length - 1].declarations.push([
      statement.slice(0, colon).trim(),
      statement.slice(colon + 1).trim(),
    ]);
  };
  for (let i = 0; i < css.length; ) {
    const next = skipOpaque(css, i);
    if (next > i) {
      if (css[i] !== '/') text += css.slice(i, next);
      i = next;
      continue;
    }
    const char = css[i++];
    if (char === '\\') {
      text += char + css[i++];
    } else if (char === '{') {
      const rule: Rule = {
        path: [...stack[stack.length - 1].path, text.trim()],
        declarations: [],
      };
      rules.push(rule);
      stack.push(rule);
      text = '';
    } else if (char === '}') {
      flush();
      stack.pop();
    } else if (char === ';' && parens === 0) {
      flush();
    } else {
      if (char === '(') parens++;
      if (char === ')') parens--;
      text += char;
    }
  }
  return rules;
}

/** Splits at `separator` outside parentheses; a space means any whitespace. */
export function splitTop(value: string, separator: ',' | ' ' | '/'): string[] {
  const parts: string[] = [];
  let depth = 0;
  let part = '';
  for (const char of value) {
    if (char === '(') depth++;
    if (char === ')') depth--;
    const isSeparator =
      depth === 0 && (separator === ' ' ? /\s/.test(char) : char === separator);
    if (isSeparator) {
      parts.push(part.trim());
      part = '';
    } else part += char;
  }
  parts.push(part.trim());
  return separator === ' ' ? parts.filter(Boolean) : parts;
}

/**
 * Declarations of every rule with a selector matching `selector`, later ones
 * winning. Rules nested inside a matching rule do not count.
 */
export function declarations(css: string, selector: RegExp): TokenMap {
  const found = new Map<string, string>();
  for (const { path, declarations: own } of parseRules(css)) {
    if (!splitTop(path[path.length - 1], ',').some((s) => selector.test(s)))
      continue;
    for (const [name, value] of own) found.set(name, value);
  }
  return found;
}

// --- var() ------------------------------------------------------------------

function substitute(
  tokens: TokenMap,
  value: string,
  seen: readonly string[],
): string {
  let out = '';
  for (let i = 0; i < value.length; ) {
    const at = value.indexOf('var(', i);
    if (at < 0) return out + value.slice(i);
    out += value.slice(i, at);
    let end = at + 4;
    for (let depth = 1; depth > 0; end++) {
      if (end >= value.length) throw new Error(`unclosed var() in ${value}`);
      if (value[end] === '(') depth++;
      if (value[end] === ')') depth--;
    }
    const inner = value.slice(at + 4, end - 1);
    const [name] = splitTop(inner, ',');
    const comma = inner.indexOf(',');
    const target = tokens.get(name);
    if (target !== undefined && target !== 'initial') {
      if (seen.includes(name))
        throw new Error(`cycle: ${[...seen, name].join(' -> ')}`);
      out += substitute(tokens, target, [...seen, name]);
    } else if (comma >= 0) {
      out += substitute(tokens, inner.slice(comma + 1).trim(), seen);
    } else {
      throw new Error(`unresolved ${name}`);
    }
    i = end;
  }
  return out;
}

/** Substitutes `var()` in any CSS value. */
export function resolveText(tokens: TokenMap, value: string): string {
  return substitute(tokens, value, []);
}

/** The token's value without `var()`; throws when it is unknown or `initial`. */
export function resolveValue(tokens: TokenMap, name: string): string {
  return resolveText(tokens, `var(${name})`);
}

/** As `resolveValue`, but a token that is deliberately `initial` stays so. */
export function resolveFrozen(tokens: TokenMap, name: string): string {
  return tokens.get(name) === 'initial'
    ? 'initial'
    : resolveValue(tokens, name).replace(/\s+/g, ' ');
}

// --- colours ----------------------------------------------------------------

/** Unclipped, so that a mix of an out-of-gamut colour stays exact. */
type Lab = { l: number; a: number; b: number; alpha: number };
type Polar = { l: number; c: number; h: number | null; alpha: number };

const KEYWORDS: Record<string, string> = {
  white: '#ffffff',
  black: '#000000',
  transparent: '#00000000',
};

const RADIANS = Math.PI / 180;

function component(text: string, percentOf: number): number {
  if (text === 'none') return 0;
  const match = /^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(%|deg)?$/i.exec(
    text,
  );
  if (!match) throw new Error(`not a number: ${text}`);
  const n = Number(match[1]);
  return match[2] === '%' ? (n / 100) * percentOf : n;
}

/** Channels and alpha of a modern or legacy colour function. */
function channels(args: string): string[] {
  const legacy = splitTop(args, ',');
  if (legacy.length > 1) return legacy;
  const [colour, alpha] = splitTop(args, '/');
  return [...splitTop(colour, ' '), ...(alpha ? [alpha] : [])];
}

function expandHex(hex: string): string {
  return hex.length <= 5 ? hex.replace(/[0-9a-f]/gi, '$&$&') : hex;
}

function literal(value: string): Rgba | Polar | null {
  const text = KEYWORDS[value] ?? value;
  if (/^#[0-9a-f]+$/i.test(text)) {
    const hex = expandHex(text);
    return {
      rgb: parseHex(hex.slice(0, 7)),
      a: hex.length === 9 ? parseInt(hex.slice(7), 16) / 255 : 1,
    };
  }
  const call = /^(rgba?|oklch)\((.*)\)$/s.exec(text);
  if (!call) return null;
  const parts = channels(call[2]);
  if (parts.length < 3 || parts.length > 4)
    throw new Error(`cannot read ${value}`);
  const a = parts[3] === undefined ? 1 : component(parts[3], 1);
  if (call[1] === 'oklch')
    return {
      l: component(parts[0], 1),
      c: component(parts[1], 0.4),
      h: component(parts[2], 360),
      alpha: a,
    };
  const [r, g, b] = parts.map((p) => component(p, 255) / 255);
  return { rgb: [r, g, b], a };
}

function toPolar(value: string): Polar {
  const colour = literal(value);
  if (colour && 'l' in colour) return colour;
  if (colour) {
    const { l, c, h } = rgbToOklch(colour.rgb);
    return { l, c, h: c < 1e-4 ? null : h, alpha: colour.a };
  }
  const mix = /^color-mix\((.*)\)$/s.exec(value);
  if (!mix) throw new Error(`not a colour: ${value}`);
  return mixPolar(splitTop(mix[1], ','));
}

const toLab = ({ l, c, h, alpha }: Polar): Lab => ({
  l,
  a: c * Math.cos((h ?? 0) * RADIANS),
  b: c * Math.sin((h ?? 0) * RADIANS),
  alpha,
});

function mixPolar([space, ...inputs]: string[]): Polar {
  if (!/^in (oklab|oklch)$/.test(space) || inputs.length !== 2)
    throw new Error(`unsupported color-mix(${space}, …)`);
  const [first, second] = inputs.map((input) => {
    const parts = splitTop(input, ' ');
    const at = parts.findIndex((p) => /^[\d.]+%$/.test(p));
    const share = at < 0 ? null : component(parts.splice(at, 1)[0], 1);
    return { colour: toPolar(parts.join(' ')), share };
  });
  const p = first.share ?? 1 - (second.share ?? 0.5);
  const q = second.share ?? 1 - p;
  const total = p + q;
  const wp = (p / total) * first.colour.alpha;
  const wq = (q / total) * second.colour.alpha;
  const alpha = (wp + wq) * Math.min(1, total);
  const mean = (x: number, y: number) =>
    wp + wq === 0 ? 0 : (x * wp + y * wq) / (wp + wq);
  if (space === 'in oklab') {
    const x = toLab(first.colour);
    const y = toLab(second.colour);
    const a = mean(x.a, y.a);
    const b = mean(x.b, y.b);
    return {
      l: mean(x.l, y.l),
      c: Math.hypot(a, b),
      h: Math.atan2(b, a) / RADIANS,
      alpha,
    };
  }
  // Hue is not premultiplied and takes the shorter arc; a missing one is the other's.
  const h1 = first.colour.h ?? second.colour.h ?? 0;
  const h2 = second.colour.h ?? h1;
  const arc = ((h2 - h1 + 540) % 360) - 180;
  return {
    l: mean(first.colour.l, second.colour.l),
    c: mean(first.colour.c, second.colour.c),
    h: h1 + (arc * q) / total,
    alpha,
  };
}

/** Evaluates a resolved CSS colour to what the browser paints. */
export function evalColor(value: string): Rgba {
  const text = value.trim();
  const colour = literal(text);
  if (colour && 'rgb' in colour) return colour;
  const { l, c, h, alpha } = colour ?? toPolar(text);
  return { rgb: oklchToRgbClipped({ l, c, h: h ?? 0 }), a: alpha };
}

// --- comparing values -------------------------------------------------------

const COLOR_START =
  /(?:oklch|rgba?|color-mix)\(|#[0-9a-f]{3,8}\b|\b(?:white|black|transparent)\b/gi;

/** `value` with colours cut out, and the colours. */
function dissect(value: string): { skeleton: string; colors: Rgba[] } {
  const colors: Rgba[] = [];
  let skeleton = '';
  let from = 0;
  COLOR_START.lastIndex = 0;
  for (let m = COLOR_START.exec(value); m; m = COLOR_START.exec(value)) {
    let end = m.index + m[0].length;
    if (m[0].endsWith('('))
      for (let depth = 1; depth > 0; end++) {
        if (value[end] === '(') depth++;
        if (value[end] === ')') depth--;
      }
    colors.push(evalColor(value.slice(m.index, end)));
    skeleton += `${value.slice(from, m.index)}<c>`;
    from = end;
    COLOR_START.lastIndex = end;
  }
  skeleton = (skeleton + value.slice(from))
    .replace(/\s+/g, ' ')
    .replace(/\s*,\s*/g, ', ')
    .replace(/\(\s+/g, '(')
    .replace(/\s+\)/g, ')')
    .trim()
    // Tailwind writes the positions a gradient has by default.
    .replace(/, <c> 0%, <c> 50%, <c> 100%\)/g, ', <c>, <c>, <c>)')
    .replace(/, <c> 0%, <c> 100%\)/g, ', <c>, <c>)');
  return { skeleton, colors };
}

/** Every colour a resolved value holds: gradient stops, shadow colours. */
export const colorsIn = (value: string): Rgba[] => dissect(value).colors;

const TOLERANCE = 1 / 255 + 1e-6;

function sameColor(a: Rgba, b: Rgba): boolean {
  if (Math.abs(a.a - b.a) > TOLERANCE) return false;
  if (a.a === 0 && b.a === 0) return true;
  return a.rgb.every((v, i) => Math.abs(v - b.rgb[i]) <= TOLERANCE);
}

/** Equal text, with colours equal to within 1/255 per channel. */
export function sameValue(a: string, b: string): boolean {
  const x = dissect(a);
  const y = dissect(b);
  return (
    x.skeleton === y.skeleton &&
    x.colors.length === y.colors.length &&
    x.colors.every((colour, i) => sameColor(colour, y.colors[i]))
  );
}

/** One message per fixture token that `current` lacks or paints differently. */
export function tokenDrift(
  fixture: Record<string, string>,
  current: TokenMap,
): string[] {
  return Object.entries(fixture).flatMap(([name, expected]) => {
    if (!current.has(name)) return [`${name} is not defined`];
    const actual = resolveFrozen(current, name);
    return sameValue(expected, actual)
      ? []
      : [`${name}: expected ${expected}, got ${actual}`];
  });
}

/** Baselines are add-only: throws when an existing entry would change. */
export function mergeFrozen<T>(
  existing: Record<string, T>,
  computed: Record<string, T>,
): Record<string, T> {
  for (const [name, value] of Object.entries(existing))
    if (
      name in computed &&
      JSON.stringify(computed[name]) !== JSON.stringify(value)
    )
      throw new Error(
        `${name} is frozen at ${JSON.stringify(value)}, computed ${JSON.stringify(computed[name])}`,
      );
  return Object.fromEntries(
    Object.entries({ ...computed, ...existing }).sort(([a], [b]) =>
      a < b ? -1 : 1,
    ),
  );
}

// --- contrast ---------------------------------------------------------------

const over = (top: Rgba, under: Rgba): Rgba => {
  const a = top.a + under.a * (1 - top.a);
  if (a === 0) return { rgb: [0, 0, 0], a: 0 };
  return { rgb: blend(top.rgb, top.a / a, under.rgb), a };
};

const brighten = ({ rgb, a }: Rgba, amount: number): Rgba => {
  const [r, g, b] = rgb.map((v) => Math.min(1, v * amount));
  return { rgb: [r, g, b], a };
};

/** The colours a layer paints: one, or every stop of a gradient, or none. */
export function layerColors(
  tokens: TokenMap,
  { token, alpha = 1 }: Layer,
): Rgba[] {
  if (tokens.get(token) === 'initial') return [];
  const value = resolveValue(tokens, token);
  if (value === 'none') return [];
  const colors = value.includes('gradient(')
    ? colorsIn(value)
    : [evalColor(value)];
  return colors.map(({ rgb, a }) => ({ rgb, a: a * alpha }));
}

function filterAmount(tokens: TokenMap, filter: string | undefined): number {
  if (!filter) return 1;
  const value = resolveValue(tokens, filter);
  if (value === 'none') return 1;
  const match = /^brightness\(([\d.]+)\)$/.exec(value);
  if (!match) throw new Error(`unsupported filter ${value}`);
  return Number(match[1]);
}

/** `layers` painted onto each other, bottom to top, for every gradient stop. */
export function paint(tokens: TokenMap, layers: readonly Layer[]): Rgba[] {
  let stacks: Rgba[] = [{ rgb: [0, 0, 0], a: 0 }];
  for (const layer of layers) {
    const colors = layerColors(tokens, layer);
    if (colors.length)
      stacks = stacks.flatMap((under) => colors.map((top) => over(top, under)));
  }
  return stacks;
}

/**
 * Lowest contrast of the pair over all gradient stops. `on[0]` is the page;
 * the layers above it are the element, which a filter or the disabled opacity
 * changes together with the label, as the browser does.
 */
export function measurePair(tokens: TokenMap, pair: ContrastPair): number {
  const page = layerColors(tokens, pair.on[0]);
  const amount = filterAmount(tokens, pair.filter);
  const opacity =
    pair.group === 'disabled'
      ? Number(resolveValue(tokens, '--disabled-opacity'))
      : 1;
  const stacks = paint(tokens, pair.on.slice(1));

  let worst = Infinity;
  for (const surface of page) {
    if (surface.a < 1)
      throw new Error(`${pair.id}: ${pair.on[0].token} is translucent`);
    for (const stack of stacks)
      for (const label of layerColors(tokens, pair.fg)) {
        const paint = (colour: Rgba): Rgb => {
          const { rgb, a } = brighten(colour, amount);
          return blend(rgb, a * opacity, surface.rgb);
        };
        worst = Math.min(
          worst,
          contrast(paint(over(label, stack)), paint(stack)),
        );
      }
  }
  return worst;
}

// --- themes -----------------------------------------------------------------

const customProperties = (css: string, selector: RegExp): TokenMap =>
  new Map(
    [...declarations(css, selector)].filter(([name]) => name.startsWith('--')),
  );

const readStyles = (file: string) =>
  readFileSync(`${APP_DIR}styles/${file}`, 'utf8');

const layers = new Map<string, TokenMap>();

function layerOf(file: string, selector: RegExp): TokenMap {
  let found = layers.get(file);
  if (!found) {
    found = customProperties(readStyles(file), selector);
    layers.set(file, found);
  }
  return found;
}

export const domainTokens = () => layerOf('domain.css', /^\[data-theme\]$/);
export const recipeTokens = () =>
  layerOf('theme-recipes.css', /^\[data-theme\]$/);

/** What the theme's own file declares. */
export const themeFileTokens = (id: ThemeId) =>
  layerOf(`themes/${id}.css`, new RegExp(`^\\[data-theme=(['"]?)${id}\\1\\]$`));

const themes = new Map<ThemeId, TokenMap>();

/** Every token under `data-theme={id}`, with `overrides` as inline style. */
export function themeTokens(
  id: ThemeId,
  overrides?: Record<string, string>,
): TokenMap {
  let tokens = themes.get(id);
  if (!tokens) {
    tokens = new Map([
      ...domainTokens(),
      ...recipeTokens(),
      ...themeFileTokens(id),
    ]);
    themes.set(id, tokens);
  }
  return overrides
    ? new Map([...tokens, ...Object.entries(overrides)])
    : tokens;
}

// --- neon at the base commit ------------------------------------------------

/** `app.css` before the theming refactor. Needs the base commit: writers only. */
export function baseCss(): string {
  return execFileSync('git', ['show', `${BASE_COMMIT}:frontend/app/app.css`], {
    cwd: APP_DIR,
    encoding: 'utf8',
    maxBuffer: 1 << 24,
  });
}

function neonTokensOf(css: string): TokenMap {
  const tokens = new Map<string, string>();
  for (const selector of [/^:root$/, /^\.dark$/])
    for (const [name, value] of declarations(css, selector))
      if (name.startsWith('--')) tokens.set(name, value);
  for (const [old, name] of Object.entries(RENAMED_BASE_TOKENS)) {
    const value = tokens.get(old);
    if (value === undefined) continue;
    tokens.delete(old);
    tokens.set(name, value);
  }
  for (const name of REMOVED_BASE_TOKENS) tokens.delete(name);
  for (const [name, value] of Object.entries(NEON_BASE_EXPR))
    tokens.set(name, value);
  return tokens;
}

/** Neon at the base commit, under the names of the token contract. */
export function baseNeonTokens(): TokenMap {
  return neonTokensOf(baseCss());
}

/** Neon in the working tree. */
export function currentNeonTokens(): TokenMap {
  return themeTokens('neon');
}

type Compiler = Awaited<
  ReturnType<(typeof import('@tailwindcss/node'))['compile']>
>;
let compiler: Compiler | undefined;

/** `property` as Tailwind compiles it for `classes` against the base app.css. */
export async function compiledClassValue(
  classes: string,
  property: string,
  base: TokenMap,
): Promise<string> {
  // Loaded here because it registers Node module hooks on import.
  const { compile } = await import('@tailwindcss/node');
  compiler ??= await compile(baseCss(), {
    base: APP_DIR,
    onDependency: () => {},
  });
  const candidates = classes.split(' ');
  // build() accumulates, so the output also holds earlier candidates.
  const rules = parseRules(compiler.build(candidates));
  const scope = new Map<string, string>();
  for (const { path, declarations: own } of rules) {
    const property = /^@property (--[\w-]+)$/.exec(path[path.length - 1]);
    const initial = own.find(([name]) => name === 'initial-value')?.[1];
    if (property && initial !== undefined) scope.set(property[1], initial);
  }
  for (const { path, declarations: own } of rules)
    if (path.includes('@layer theme'))
      for (const [name, value] of own) scope.set(name, value);
  for (const [name, value] of base) scope.set(name, value);
  for (const [old, name] of Object.entries(RENAMED_BASE_TOKENS))
    scope.set(old, `var(${name})`);
  const used = new Set<string>();
  for (const { path, declarations: own } of rules) {
    const selector = path
      // The whole prelude too: an arbitrary value may hold a comma.
      .flatMap((p) => [p, ...splitTop(p, ',')])
      .map((p) => p.replace(/\\(.)/g, '$1'));
    const candidate = candidates.find((c) => selector.includes(`.${c}`));
    if (!candidate) continue;
    used.add(candidate);
    for (const [name, value] of own) scope.set(name, value);
  }
  const missing = candidates.filter((c) => !used.has(c));
  if (missing.length) throw new Error(`no CSS for ${missing.join(' ')}`);
  const value = scope.get(property);
  if (value === undefined) throw new Error(`${classes} sets no ${property}`);
  return resolveText(scope, value).replace(/\s+/g, ' ').trim();
}
