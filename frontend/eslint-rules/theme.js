// Classes that tie a component to one theme: fixed ink, gradients built from
// theme colours, and surface tokens used where an ink or a fill belongs.
import { utilityOf } from './colors.js';

const THEMED = [
  'primary',
  'secondary',
  'accent',
  'selection',
  'interactive',
  'success',
  'warning',
  'error',
  'info',
  'destructive',
].join('|');

const FIXED_INK =
  /^(?:text|fill|stroke|caret|decoration|placeholder)-(?:white|black)(?:\/\S+)?$/;
/** text-shadow in either arbitrary form, holding a colour of any kind. */
const FIXED_SHADOW =
  /^(?:\[text-shadow:|text-shadow-\[).*(?:#[0-9a-f]{3,8}\b|(?<![a-z-])(?:(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\(|(?:black|white)(?![a-z-])))/i;
/** Tailwind's own text shadows are black in every theme. */
const NAMED_SHADOW = /^text-shadow-(?:2xs|xs|sm|md|lg|black|white)(?:\/\S+)?$/;
const THEME_STOP = new RegExp(
  `^(?:from|via|to)-(?:${THEMED})(?:-[a-z-]+)?(?:/\\S+)?$`,
);
const SURFACE_INK = /^text-(?:accent|secondary)(?:\/\S+)?$/;
const DESTRUCTIVE = /^bg-destructive(?:\/(\S+))?$/;
const LABEL =
  /^text-(?:foreground|foreground-strong|fill-foreground|destructive-foreground|on-media)(?:\/\S+)?$/;

/** Tints up to this opacity keep the readable --destructive. */
const MAX_TINT = 25;

/** A class without its variants and important mark. */
const plain = (token) => utilityOf(token).replace(/^!|!$/g, '');

const isLabelFill = (name) => {
  const match = DESTRUCTIVE.exec(name);
  if (!match) return false;
  return match[1] === undefined || !(Number(match[1]) <= MAX_TINT);
};

/**
 * A rule over class strings. `find` gets every class of one string and returns
 * the test for each: a message id, or something falsy.
 */
function classRule(description, messages, find) {
  return {
    meta: {
      type: 'problem',
      docs: { description },
      messages,
      schema: [],
    },
    create(context) {
      const { sourceCode } = context;

      /** The nodes make up one class string. */
      function check(nodes) {
        const tokens = nodes.flatMap((node) =>
          [...sourceCode.getText(node).matchAll(/\S+/g)].map((m) => {
            const token = m[0].replace(/^[`'"}]+|[`'"$]+$|\$\{$/g, '');
            const start = node.range[0] + m.index + m[0].indexOf(token);
            return { node, token, start, name: plain(token) };
          }),
        );
        const messageFor = find(tokens.map(({ name }) => name));
        for (const { node, token, start, name } of tokens) {
          const messageId = messageFor(name);
          if (!messageId) continue;
          context.report({
            node,
            loc: {
              start: sourceCode.getLocFromIndex(start),
              end: sourceCode.getLocFromIndex(start + token.length),
            },
            messageId,
            data: { token },
          });
        }
      }

      return {
        Literal(node) {
          if (typeof node.value === 'string') check([node]);
        },
        TemplateLiteral(node) {
          check(node.quasis);
        },
      };
    },
  };
}

export const noFixedInk = classRule(
  'Black or white text and icons, and fixed label shadows, which only suit some themes',
  {
    ink: '"{{token}}" is the same in every theme. By what is under it: foreground-strong (page, card), fill-foreground (a *-fill), primary-fill-foreground (the main gradient), text-on-media (photo, scrim, domain color) or text-on-bright (bright data color). See docs/THEMING-GUIDE.md.',
    shadow:
      '"{{token}}" is the same in every theme, and wrong under a dark label. Use [text-shadow:var(--label-shadow)], var(--label-shadow-soft) or var(--label-shadow-tint). See docs/THEMING-GUIDE.md.',
  },
  () => (name) =>
    (FIXED_INK.test(name) && 'ink') ||
    ((FIXED_SHADOW.test(name) || NAMED_SHADOW.test(name)) && 'shadow'),
);

export const noInlineThemeGradient = classRule(
  'Gradients assembled from theme colours, which a flat theme cannot switch off',
  {
    gradient:
      '"{{token}}" builds a gradient from a theme color. Read a background token the theme defines: bg-brand-* or [background-image:var(--brand-*-bg)]. See docs/THEMING-GUIDE.md.',
  },
  () => (name) => THEME_STOP.test(name) && 'gradient',
);

export const noSurfaceAsInk = classRule(
  'Surface colours used as text, or as the fill under a label',
  {
    ink: '"{{token}}" is a surface color. Use text-accent-ink or text-secondary-ink for text and icons.',
    fill: '"{{token}}" is too light under a label. Use bg-destructive-fill with text-fill-foreground, or a tint of at most /25.',
  },
  (names) => {
    const labelled = names.some((name) => LABEL.test(name));
    return (name) =>
      (SURFACE_INK.test(name) && 'ink') ||
      (labelled && isLabelFill(name) && 'fill');
  },
);
