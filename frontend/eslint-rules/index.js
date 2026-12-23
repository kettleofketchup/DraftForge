import { iconOnlyButtonSize, noButtonSizeOverride } from './button-sizing.js';
import {
  dedupeRawColors,
  noArbitraryColorLiterals,
  noRawColorStrings,
} from './colors.js';
import userDisplay from './user-display.js';

export default {
  meta: { name: 'draftforge' },
  rules: {
    ...userDisplay.rules,
    'no-button-size-override': noButtonSizeOverride,
    'icon-only-button-size': iconOnlyButtonSize,
    'no-raw-color-strings': noRawColorStrings,
    'no-arbitrary-color-literals': noArbitraryColorLiterals,
  },
  processors: { 'dedupe-raw-colors': dedupeRawColors },
};
