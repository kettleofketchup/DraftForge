/**
 * Neon's values for the tokens the contract adds, written against the tokens
 * of the base commit, and where each value comes from there.
 */

const mix = (token: string, percent: number) =>
  `color-mix(in oklab, var(${token}) ${percent}%, transparent)`;
const gradient = (to: string, ...stops: string[]) =>
  `linear-gradient(${to} in oklab, ${stops.join(', ')})`;

export const NEON_BASE_EXPR: Record<string, string> = {
  // Ink
  '--foreground-strong': '#ffffff',
  '--accent-ink': 'var(--accent)',
  '--secondary-ink': 'var(--secondary)',
  '--secondary-ink-hover': 'var(--secondary-hover)',
  '--on-media': '#ffffff',
  '--on-bright': '#000000',
  '--ban-ink': 'var(--ban)',
  '--discord-ink': 'var(--discord)',
  '--draft-normal-ink': 'var(--draft-normal)',
  '--draft-shuffle-ink': 'var(--draft-shuffle)',
  '--role-admin-ink': 'var(--role-admin)',
  '--role-staff-ink': 'var(--role-staff)',

  // Status
  '--error-strong-bg': mix('--error', 30),

  // Main action
  '--primary-fill': 'oklch(0.606 0.25 292.717)',
  '--primary-fill-end': 'oklch(0.623 0.214 259.815)',
  '--primary-fill-foreground': '#ffffff',
  '--primary-fill-muted': mix('--primary-fill-foreground', 50),
  '--primary-fill-border': 'transparent',
  '--primary-fill-hover': 'var(--primary-fill)',
  '--primary-fill-hover-end': 'var(--primary-fill-end)',
  '--primary-fill-hover-filter': 'brightness(1.1)',
  '--primary-fill-inset': mix('--input', 30),
  '--primary-fill-inset-hover': mix('--input', 50),

  // Coloured fills
  '--success-fill': 'var(--success)',
  '--warning-fill': 'var(--warning)',
  '--interactive-fill': 'var(--interactive)',
  '--accent-fill': 'var(--accent)',
  '--selection-fill': 'var(--selection)',
  '--destructive-fill': 'var(--destructive)',
  '--fill-foreground': '#ffffff',
  '--accent-fill-hover': mix('--primary', 90),

  // Disabled
  '--disabled-bg': 'var(--muted-foreground)',
  '--disabled-foreground': 'var(--base-50)',
  '--disabled-opacity': '0.7',
  '--disabled-image': 'initial',
  '--disabled-icon': '#ffffff',

  // Glow
  '--glow-error': 'color-mix(in oklch, var(--error) 50%, transparent)',
  '--elevated-ring': mix('--primary', 10),

  // Surface backgrounds
  '--brand-gradient-hover':
    'linear-gradient(to right, var(--primary-fill-hover), var(--primary-fill-hover-end))',
  '--brand-error-bg': gradient(
    'to right',
    mix('--error', 20),
    mix('--selection', 20),
  ),
  '--brand-error-bg-hover': 'var(--brand-error-bg)',
  '--brand-hero-bg': gradient(
    'to bottom right',
    mix('--primary', 5),
    'transparent',
    mix('--accent', 5),
  ),
  '--brand-cta-bg': gradient(
    'to right',
    mix('--primary', 10),
    mix('--accent', 5),
    mix('--primary', 10),
  ),
  '--hero-blob-1': mix('--primary', 10),
  '--hero-blob-2': mix('--accent', 10),

  // Control backgrounds
  '--brand-secondary-bg': gradient(
    'to right',
    mix('--selection', 30),
    mix('--accent', 25),
  ),
  '--brand-secondary-bg-hover': gradient(
    'to right',
    mix('--selection', 40),
    mix('--accent', 40),
  ),
  '--brand-edit-bg': gradient(
    'to bottom right',
    mix('--selection', 80),
    mix('--success', 40),
    mix('--success', 55),
  ),
  '--brand-edit-bg-hover': gradient(
    'to bottom right',
    mix('--selection', 90),
    mix('--success', 55),
    mix('--success', 70),
  ),
  '--brand-highlight-bg': gradient(
    'to right',
    mix('--secondary', 40),
    mix('--selection', 35),
  ),
  '--brand-highlight-bg-hover': gradient(
    'to right',
    mix('--secondary', 60),
    mix('--selection', 50),
  ),
  '--brand-close-bg': gradient(
    'to right',
    mix('--destructive', 75),
    mix('--selection', 50),
  ),
  '--brand-close-bg-hover': gradient(
    'to right',
    mix('--destructive', 90),
    mix('--selection', 65),
  ),
  '--brand-error-action-bg': gradient(
    'to right',
    mix('--destructive', 60),
    mix('--selection', 40),
  ),
  '--brand-error-action-bg-hover': gradient(
    'to right',
    mix('--destructive', 70),
    mix('--selection', 50),
  ),
  '--brand-control-bg': gradient(
    'to right',
    mix('--selection', 20),
    mix('--accent', 15),
  ),
  '--brand-control-bg-hover': gradient(
    'to right',
    mix('--selection', 30),
    mix('--accent', 25),
  ),
  '--brand-control-bg-open': gradient(
    'to right',
    mix('--selection', 35),
    mix('--accent', 35),
  ),
  '--brand-control-bg-checked': gradient(
    'to right',
    mix('--selection', 40),
    mix('--accent', 40),
  ),
  '--radio-indicator-bg': gradient(
    'to bottom right',
    'var(--primary)',
    'var(--interactive)',
  ),
  '--brand-title-bg': gradient(
    'to right',
    'var(--primary)',
    'var(--accent)',
    'var(--primary)',
  ),
  '--control-hover-base': mix('--primary', 90),

  // Control edges
  '--secondary-edge': mix('--primary', 70),
  '--select-edge': mix('--primary', 60),
  '--select-edge-hover': mix('--primary', 80),
  '--select-edge-open': 'var(--primary)',
  '--node-edge': '#ffffff',

  // Labels
  '--label-shadow':
    '0 1px 0 rgba(0, 0, 0, 0.85), 0 2px 3px rgba(0, 0, 0, 0.5), 0 0 10px var(--glow-interactive)',
  '--label-shadow-tint':
    '0 1px 0 rgba(0, 0, 0, 0.85), 0 2px 3px rgba(0, 0, 0, 0.5)',
  '--label-shadow-soft': '0 1px 2px rgba(0, 0, 0, 0.5)',
  '--icon-shadow': '0 1px 0 rgba(0, 0, 0, 0.65)',
  '--icon-shadow-soft': '1px 1px 1px rgba(0, 0, 0, 0.5)',

  // Shape
  '--control-radius': '0.25rem',
  '--button-radius': 'calc(var(--radius) - 2px)',
  '--panel-radius': 'calc(var(--radius) + 4px)',
  '--card-radius': '1.25rem',
  '--section-radius': '0px',

  // Depth
  '--elevation': '1',
  '--card-edge': '0 0 #0000',
  '--card-lip': '4px',
  '--card-shadow':
    '0 4px 6px -1px rgba(0, 0, 0, 0.2), 0 10px 15px -3px rgba(0, 0, 0, 0.15), 0 20px 25px -5px rgba(0, 0, 0, 0.1), inset 0 1px 0 rgba(255, 255, 255, 0.05)',
  '--card-shadow-hover':
    '0 6px 8px -1px rgba(0, 0, 0, 0.25), 0 12px 20px -3px rgba(0, 0, 0, 0.2), 0 24px 30px -5px rgba(0, 0, 0, 0.15), inset 0 1px 0 rgba(255, 255, 255, 0.08)',
  '--card-shadow-active':
    '0 2px 4px -1px rgba(0, 0, 0, 0.2), 0 4px 6px -3px rgba(0, 0, 0, 0.15), inset 0 1px 0 rgba(255, 255, 255, 0.05)',
  '--card-lift': '-2px',
  '--button-highlight': 'inset 0 1px 0 rgba(255, 255, 255, 0.18)',
  '--button-highlight-tint': 'inset 0 1px 0 rgba(0, 0, 0, 0.3)',

  // Fields and focus
  '--field-border': 'var(--border)',
  '--field-border-quiet': 'var(--input)',
  '--focus-halo': mix('--ring', 50),

  // Type
  '--body-font': 'system-ui, Avenir, Helvetica, Arial, sans-serif',
  '--heading-font': 'var(--body-font)',
  '--heading-weight-medium': '500',
  '--heading-weight-semibold': '600',
  '--heading-weight-bold': '700',
  '--heading-tracking': 'normal',
  '--heading-size-adjust': 'none',
  '--button-weight': '500',
  '--link-cue': 'none',
};

/** Narrows a resolved property to the part the token holds. */
type Pick = (value: string) => string;

export type NeonBaseSource =
  | { classes: string; property: string; pick?: Pick }
  | { selector: string; property: string; pick?: Pick }
  | { none: string };

const COLOR = /(?:oklch|rgba?|color-mix)\((?:[^()]|\([^()]*\))*\)/g;
const colorAt =
  (index: number): Pick =>
  (value) =>
    value.match(COLOR)?.[index] ?? '';
const argument: Pick = (value) => /^[\w-]+\((.*)\)$/s.exec(value)?.[1] ?? '';
const fraction: Pick = (value) => String(parseFloat(value) / 100);

const brandGradient = '[background-image:var(--brand-gradient)]';
const text = (classes: string) => ({ classes, property: 'color' });
const fill = (classes: string) => ({ classes, property: 'background-color' });
const image = (classes: string) => ({ classes, property: 'background-image' });
const card = (state = '') => ({
  selector: `.card-3d${state}`,
  property: 'box-shadow',
});

/**
 * Where each value comes from at the base commit: compiled classes, or a rule
 * of its app.css. `none` = the token switches off something neon does not have.
 */
export const NEON_BASE_SOURCE: Record<string, NeonBaseSource> = {
  '--foreground-strong': text('text-white'),
  '--accent-ink': text('text-accent'),
  '--secondary-ink': text('text-secondary'),
  '--secondary-ink-hover': text('text-secondary-hover'),
  '--on-media': text('text-white'),
  '--on-bright': text('text-black'),
  '--ban-ink': text('text-ban'),
  '--discord-ink': text('text-discord'),
  '--draft-normal-ink': text('text-draft-normal'),
  '--draft-shuffle-ink': text('text-draft-shuffle'),
  '--role-admin-ink': text('text-role-admin'),
  '--role-staff-ink': text('text-role-staff'),

  '--error-strong-bg': fill('bg-error/30'),

  '--primary-fill': { ...image(brandGradient), pick: colorAt(0) },
  '--primary-fill-end': { ...image(brandGradient), pick: colorAt(1) },
  '--primary-fill-foreground': text('text-white'),
  '--primary-fill-muted': text('text-white/50'),
  '--primary-fill-border': {
    none: 'the main button has no visible border today',
  },
  '--primary-fill-hover': { ...image(brandGradient), pick: colorAt(0) },
  '--primary-fill-hover-end': { ...image(brandGradient), pick: colorAt(1) },
  '--primary-fill-hover-filter': {
    classes: 'hover:brightness-110',
    property: '--tw-brightness',
    pick: (value) => `brightness(${fraction(argument(value))})`,
  },

  '--success-fill': fill('bg-success'),
  '--warning-fill': fill('bg-warning'),
  '--interactive-fill': fill('bg-interactive'),
  '--accent-fill': fill('bg-accent'),
  '--selection-fill': fill('bg-selection'),
  '--destructive-fill': fill('bg-destructive'),
  '--fill-foreground': text('text-white'),
  '--accent-fill-hover': fill('hover:bg-primary/90'),

  '--primary-fill-inset': fill('dark:bg-input/30'),
  '--primary-fill-inset-hover': fill('dark:hover:bg-input/50'),
  '--disabled-bg': fill('disabled:bg-muted-foreground'),
  '--disabled-foreground': text('disabled:text-base-50'),
  '--disabled-opacity': {
    classes: 'disabled:opacity-70',
    property: 'opacity',
    pick: fraction,
  },
  '--disabled-image': {
    none: 'a disabled button keeps its own gradient, which is the fallback',
  },

  '--disabled-icon': text('text-white'),

  '--glow-error': {
    classes: 'shadow-error-glow',
    property: '--tw-shadow',
    pick: colorAt(0),
  },
  '--elevated-ring': {
    classes: 'shadow-elevated',
    property: 'box-shadow',
    pick: colorAt(2),
  },

  '--brand-gradient-hover': image(brandGradient),
  '--brand-error-bg': image('bg-gradient-to-r from-error/20 to-selection/20'),
  '--brand-error-bg-hover': image(
    'bg-gradient-to-r from-error/20 to-selection/20',
  ),
  '--brand-hero-bg': image(
    'bg-gradient-to-br from-primary/5 via-transparent to-accent/5',
  ),
  '--brand-cta-bg': image(
    'bg-gradient-to-r from-primary/10 via-accent/5 to-primary/10',
  ),
  '--hero-blob-1': fill('bg-primary/10'),
  '--hero-blob-2': fill('bg-accent/10'),

  '--brand-secondary-bg': image(
    'bg-gradient-to-r from-selection/30 to-accent/25',
  ),
  '--brand-secondary-bg-hover': image(
    'bg-gradient-to-r from-selection/30 to-accent/25 hover:from-selection/40 hover:to-accent/40',
  ),
  '--brand-edit-bg': image(
    'bg-gradient-to-br from-selection/80 via-success/40 to-success/55',
  ),
  '--brand-edit-bg-hover': image(
    'bg-gradient-to-br from-selection/80 via-success/40 to-success/55 hover:from-selection/90 hover:via-success/55 hover:to-success/70',
  ),
  '--brand-highlight-bg': image(
    'bg-gradient-to-r from-secondary/40 to-selection/35',
  ),
  '--brand-highlight-bg-hover': image(
    'bg-gradient-to-r from-secondary/40 to-selection/35 hover:from-secondary/60 hover:to-selection/50',
  ),
  '--brand-close-bg': image(
    'bg-gradient-to-r from-destructive/75 to-selection/50',
  ),
  '--brand-close-bg-hover': image(
    'bg-gradient-to-r from-destructive/75 to-selection/50 hover:from-destructive/90 hover:to-selection/65',
  ),
  '--brand-error-action-bg': image(
    'bg-gradient-to-r from-destructive/60 to-selection/40',
  ),
  '--brand-error-action-bg-hover': image(
    'bg-gradient-to-r from-destructive/60 to-selection/40 hover:from-destructive/70 hover:to-selection/50',
  ),
  '--brand-control-bg': image(
    'bg-gradient-to-r from-selection/20 to-accent/15',
  ),
  '--brand-control-bg-hover': image(
    'bg-gradient-to-r from-selection/20 to-accent/15 hover:from-selection/30 hover:to-accent/25',
  ),
  '--brand-control-bg-open': image(
    'bg-gradient-to-r from-selection/20 to-accent/15 data-[state=open]:from-selection/35 data-[state=open]:to-accent/35',
  ),
  '--brand-control-bg-checked': image(
    'data-[state=checked]:bg-gradient-to-r data-[state=checked]:from-selection/40 data-[state=checked]:to-accent/40',
  ),
  '--radio-indicator-bg': image(
    'bg-gradient-to-br from-primary to-interactive',
  ),
  '--brand-title-bg': image(
    'bg-gradient-to-r from-primary via-accent to-primary',
  ),
  '--control-hover-base': fill('hover:bg-primary/90'),

  '--secondary-edge': {
    classes: 'inset-ring-primary/70',
    property: '--tw-inset-ring-color',
  },
  '--select-edge': {
    classes: 'inset-ring-primary/60',
    property: '--tw-inset-ring-color',
  },
  '--select-edge-hover': {
    classes: 'hover:inset-ring-primary/80',
    property: '--tw-inset-ring-color',
  },
  '--select-edge-open': {
    classes: 'data-[state=open]:ring-primary',
    property: '--tw-ring-color',
  },
  '--node-edge': { classes: 'border-white', property: 'border-color' },

  '--label-shadow': {
    classes:
      '[text-shadow:_0_1px_0_rgba(0,0,0,0.85),_0_2px_3px_rgba(0,0,0,0.5),_0_0_10px_var(--glow-cyan)]',
    property: 'text-shadow',
  },
  '--label-shadow-tint': {
    classes:
      '[text-shadow:_0_1px_0_rgba(0,0,0,0.85),_0_2px_3px_rgba(0,0,0,0.5)]',
    property: 'text-shadow',
  },
  '--label-shadow-soft': {
    classes: '[text-shadow:_0_1px_2px_rgba(0,0,0,0.5)]',
    property: 'text-shadow',
  },
  '--icon-shadow': {
    classes: '[&_svg]:drop-shadow-[0_1px_0_rgba(0,0,0,0.65)]',
    property: '--tw-drop-shadow-size',
    pick: argument,
  },
  '--icon-shadow-soft': {
    classes: '[&_svg]:drop-shadow-[1px_1px_1px_rgba(0,0,0,0.5)]',
    property: '--tw-drop-shadow-size',
    pick: argument,
  },

  '--control-radius': { classes: 'rounded', property: 'border-radius' },
  '--button-radius': { classes: 'rounded-md', property: 'border-radius' },
  '--panel-radius': { classes: 'rounded-xl', property: 'border-radius' },
  '--card-radius': { classes: 'rounded-[1.25rem]', property: 'border-radius' },
  '--section-radius': { none: 'these panels have square corners today' },

  '--elevation': {
    none: 'multiplies stock shadows; 1 leaves them as they are',
  },
  '--card-edge': { none: 'cards have no edge line today' },
  '--card-lip': {
    selector: '.card-3d',
    property: 'border-bottom',
    pick: (value) => value.split(' ')[0],
  },
  '--card-shadow': card(),
  '--card-shadow-hover': card(':hover'),
  '--card-shadow-active': card(':active'),
  '--card-lift': {
    selector: '.card-3d:hover',
    property: 'transform',
    pick: argument,
  },
  '--button-highlight': {
    classes:
      'shadow-[0_8px_20px_-8px_var(--glow-violet),inset_0_1px_0_rgba(255,255,255,0.18)]',
    property: '--tw-shadow',
    pick: (value) => value.slice(value.indexOf('inset')),
  },
  '--button-highlight-tint': {
    classes:
      'shadow-black/30 shadow-[0_8px_20px_-8px_var(--glow-violet),inset_0_1px_0_rgba(255,255,255,0.18)]',
    property: '--tw-shadow',
    pick: (value) => value.slice(value.indexOf('inset')),
  },

  '--field-border': {
    classes: 'dark:border-border',
    property: 'border-color',
  },
  '--field-border-quiet': {
    classes: 'border-input',
    property: 'border-color',
  },
  '--focus-halo': {
    classes: 'focus-visible:ring-ring/50',
    property: '--tw-ring-color',
  },

  '--body-font': { selector: ':root', property: 'font-family' },
  '--heading-font': { selector: ':root', property: 'font-family' },
  '--heading-weight-medium': {
    classes: 'font-medium',
    property: 'font-weight',
  },
  '--heading-weight-semibold': {
    classes: 'font-semibold',
    property: 'font-weight',
  },
  '--heading-weight-bold': { classes: 'font-bold', property: 'font-weight' },
  '--heading-tracking': { none: 'headings have default letter spacing today' },
  '--heading-size-adjust': { none: 'no font-size-adjust is set today' },
  '--button-weight': { classes: 'font-medium', property: 'font-weight' },
  '--link-cue': { none: 'links are not underlined at rest today' },
};

export const RENAMED_BASE_TOKENS = {
  '--glow-violet': '--glow-primary',
  '--glow-cyan': '--glow-interactive',
  '--glow-sky': '--glow-info',
} as const;

/** Declared but never used at the base commit. */
export const REMOVED_BASE_TOKENS: readonly string[] = [
  '--primary-active',
  '--secondary-active',
];
