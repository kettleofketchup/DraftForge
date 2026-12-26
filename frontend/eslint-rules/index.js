import { iconOnlyButtonSize, noButtonSizeOverride } from './button-sizing.js';
import {
  dedupeRawColors,
  noArbitraryColorLiterals,
  noRawColorStrings,
} from './colors.js';
import { noFixedInk, noInlineThemeGradient, noSurfaceAsInk } from './theme.js';
import userDisplay from './user-display.js';

export default {
  meta: { name: 'draftforge' },
  rules: {
    ...userDisplay.rules,
    'no-button-size-override': noButtonSizeOverride,
    'icon-only-button-size': iconOnlyButtonSize,
    'no-raw-color-strings': noRawColorStrings,
    'no-arbitrary-color-literals': noArbitraryColorLiterals,
    'no-fixed-ink': noFixedInk,
    'no-inline-theme-gradient': noInlineThemeGradient,
    'no-surface-as-ink': noSurfaceAsInk,
  },
  processors: { 'dedupe-raw-colors': dedupeRawColors },
};
