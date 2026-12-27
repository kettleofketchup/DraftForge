import tsParser from '@typescript-eslint/parser';
import type { Rule } from 'eslint';
import { RuleTester } from 'eslint';
import { describe, it } from 'vitest';

import {
  noFixedInk,
  noInlineThemeGradient,
  noSurfaceAsInk,
} from '../../eslint-rules/theme.js';

RuleTester.describe = describe;
RuleTester.it = it;
RuleTester.itOnly = it.only;

const tester = new RuleTester({
  languageOptions: {
    parser: tsParser,
    parserOptions: { ecmaFeatures: { jsx: true } },
  },
});

/** Runs a rule over class strings; `invalid` maps a string to what it reports. */
function run(
  name: string,
  rule: Rule.RuleModule,
  messageId: string,
  valid: string[],
  invalid: Record<string, string[]>,
  extra: RuleTester.InvalidTestCase[] = [],
) {
  tester.run(name, rule, {
    valid: valid.map((classes) => `const s = '${classes}';`),
    invalid: [
      ...Object.entries(invalid).map(([classes, tokens]) => ({
        code: `const s = '${classes}';`,
        errors: tokens.map((token) => ({ messageId, data: { token } })),
      })),
      ...extra,
    ],
  });
}

run(
  'no-fixed-ink',
  noFixedInk,
  'ink',
  [
    'bg-black/40',
    'border-white/10',
    'shadow-black/30',
    'text-on-media',
    'from-black/80',
    'text-whiteish',
  ],
  {
    'text-white': ['text-white'],
    'p-2 hover:text-white/80': ['hover:text-white/80'],
    '[&_svg]:text-white': ['[&_svg]:text-white'],
    'fill-white': ['fill-white'],
    'text-black': ['text-black'],
    '!text-white stroke-black': ['!text-white', 'stroke-black'],
  },
  [
    {
      code: '<p className={`text-white ${x ? "p-1" : ""} text-black`} />',
      errors: [
        {
          messageId: 'ink',
          data: { token: 'text-white' },
          line: 1,
          column: 16,
          endColumn: 26,
        },
        { messageId: 'ink', data: { token: 'text-black' } },
      ],
    },
  ],
);

run(
  'no-fixed-ink (label shadow)',
  noFixedInk,
  'shadow',
  [
    '[text-shadow:var(--label-shadow-soft)]',
    '[text-shadow:0_0_4px_var(--black-ish)]',
    '[text-shadow:0_0_4px_color-mix(in_oklab,var(--ban)_50%,transparent)]',
    'disabled:[text-shadow:none]',
    'text-shadow-none',
    'shadow-[0_1px_2px_rgba(0,0,0,0.5)]',
  ],
  Object.fromEntries(
    [
      '[text-shadow:_0_1px_2px_rgba(0,0,0,0.5)]',
      'data-[state=active]:[text-shadow:0_1px_2px_#000]',
      '[text-shadow:0_1px_2px_black]',
      '[text-shadow:0_1px_2px_oklch(0_0_0/50%)]',
      'text-shadow-[0_1px_2px_rgb(0_0_0/0.5)]',
      'text-shadow-[0_1px_var(--x,#fff)]',
      'text-shadow-sm',
      'hover:text-shadow-black/50',
    ].map((token) => [token, [token]]),
  ),
);

run(
  'no-inline-theme-gradient',
  noInlineThemeGradient,
  'gradient',
  [
    'from-black/80',
    'to-transparent',
    'from-base-50',
    'from-radiant/20',
    'from-10%',
  ],
  {
    'from-primary/10': ['from-primary/10'],
    'via-accent': ['via-accent'],
    'hover:to-selection/50': ['hover:to-selection/50'],
    'from-success': ['from-success'],
    'to-primary-fill': ['to-primary-fill'],
  },
);

run(
  'no-surface-as-ink (ink)',
  noSurfaceAsInk,
  'ink',
  [
    'text-accent-foreground',
    'text-secondary-foreground',
    'text-secondary-ink',
    'text-text-secondary',
    'bg-accent',
  ],
  {
    'text-accent': ['text-accent'],
    'text-secondary': ['text-secondary'],
    '[&_svg]:text-secondary/50': ['[&_svg]:text-secondary/50'],
  },
);

run(
  'no-surface-as-ink (fill)',
  noSurfaceAsInk,
  'fill',
  [
    'bg-destructive/15 text-destructive',
    'bg-destructive/25 text-foreground',
    'bg-destructive-fill text-fill-foreground',
    'size-2 bg-destructive',
  ],
  {
    'bg-destructive text-foreground': ['bg-destructive'],
    'bg-destructive/50 text-foreground': ['bg-destructive/50'],
    'bg-destructive/60 text-fill-foreground': ['bg-destructive/60'],
    'hover:bg-destructive/90 text-on-media': ['hover:bg-destructive/90'],
  },
  [
    {
      code: 'const s = `bg-destructive ${x} text-foreground-strong`;',
      errors: [{ messageId: 'fill', data: { token: 'bg-destructive' } }],
    },
  ],
);
