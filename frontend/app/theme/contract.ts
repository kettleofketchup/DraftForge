// --- Tokens -----------------------------------------------------------------

const withParts = (name: string, ...parts: string[]) =>
  ['', ...parts].map((part) => `--${name}${part && `-${part}`}`);

const BASE_SCALE = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950].map(
  (step) => `--base-${step}`,
);

/** Tokens theme-recipes.css derives, so a theme file may leave them out. */
export const RECIPE_TOKENS: readonly string[] = [
  '--glow-primary',
  '--glow-interactive',
  '--glow-info',
  '--glow-error',
  '--ring',
  '--focus-halo',
  '--sidebar-primary',
  '--sidebar-ring',
  '--chart-1',
  '--heading-tracking-tight',
];

/** Surfaces that follow `--surface-hue` and `--surface-chroma`. */
export const TINTABLE_TOKENS: readonly string[] = [
  '--background',
  '--card',
  '--popover',
  '--muted',
  '--input',
  ...BASE_SCALE,
  '--sidebar',
];

/**
 * Quiet surfaces, edges and text beside those surfaces. They follow the tint
 * too, unless the theme gives them a brand colour, white or a colourless film.
 */
export const NEUTRAL_TOKENS: readonly string[] = [
  '--secondary',
  '--secondary-hover',
  '--accent',
  '--muted-foreground',
  '--text-muted',
  '--border',
  '--field-border',
  '--field-border-quiet',
  '--secondary-edge',
  '--select-edge',
  '--select-edge-hover',
  '--node-edge',
  '--elevated-ring',
  '--selection-surface',
  '--disabled-bg',
  '--sidebar-accent',
  '--sidebar-border',
];

/** Every token a theme must define, in its file or through RECIPE_TOKENS. */
export const REQUIRED_TOKENS: readonly string[] = [
  ...RECIPE_TOKENS,

  // Core
  ...TINTABLE_TOKENS,
  '--foreground',
  '--card-foreground',
  '--popover-foreground',
  ...withParts('primary', 'hover', 'foreground'),
  ...withParts('secondary', 'hover', 'foreground'),
  ...withParts('accent', 'foreground'),
  '--muted-foreground',
  ...withParts('interactive', 'foreground'),
  ...withParts('border', 'glow'),
  '--base-content',
  '--text-primary',
  '--text-secondary',
  '--text-muted',
  '--sidebar-foreground',
  '--sidebar-primary-foreground',
  ...withParts('sidebar-accent', 'foreground'),
  '--sidebar-border',
  '--chart-2',
  '--chart-3',
  '--chart-4',
  '--chart-5',

  // Ink
  '--foreground-strong',
  '--accent-ink',
  ...withParts('secondary-ink', 'hover'),

  // Status
  ...withParts('success', 'foreground', 'surface', 'tint'),
  ...withParts('warning', 'foreground', 'surface', 'tint'),
  ...withParts('error', 'foreground', 'surface', 'tint', 'strong-bg'),
  ...withParts('info', 'foreground'),
  ...withParts('destructive', 'foreground', 'hover'),
  ...withParts('selection', 'foreground', 'surface'),

  // Main action
  ...withParts(
    'primary-fill',
    'end',
    'foreground',
    'muted',
    'border',
    'hover',
    'hover-end',
    'hover-filter',
    'inset',
    'inset-hover',
  ),

  // Coloured fills
  '--success-fill',
  '--warning-fill',
  '--interactive-fill',
  ...withParts('accent-fill', 'hover'),
  '--selection-fill',
  '--destructive-fill',
  '--fill-foreground',

  // Disabled
  '--disabled-bg',
  '--disabled-foreground',
  '--disabled-opacity',
  '--disabled-image',
  '--disabled-icon',

  // Surface backgrounds
  '--brand-bg',
  ...withParts('brand-gradient', 'hover'),
  '--brand-success-bg',
  '--brand-destructive-bg',
  '--brand-warning-bg',
  ...withParts('brand-error-bg', 'hover'),
  '--brand-hero-bg',
  '--brand-cta-bg',
  '--hero-blob-1',
  '--hero-blob-2',

  // Control backgrounds
  ...withParts('brand-secondary-bg', 'hover'),
  ...withParts('brand-edit-bg', 'hover'),
  ...withParts('brand-highlight-bg', 'hover'),
  ...withParts('brand-close-bg', 'hover'),
  ...withParts('brand-error-action-bg', 'hover'),
  ...withParts('brand-control-bg', 'hover', 'open', 'checked'),
  '--radio-indicator-bg',
  '--brand-title-bg',
  '--control-hover-base',

  // Control edges
  '--secondary-edge',
  ...withParts('select-edge', 'hover', 'open'),
  '--node-edge',

  // Labels
  ...withParts('label-shadow', 'tint', 'soft'),
  ...withParts('icon-shadow', 'soft'),

  // Shape
  '--radius',
  '--control-radius',
  '--button-radius',
  '--panel-radius',
  '--card-radius',
  '--section-radius',

  // Depth
  '--elevation',
  '--elevated-ring',
  '--card-edge',
  '--card-lip',
  ...withParts('card-shadow', 'hover', 'active'),
  '--card-lift',
  ...withParts('button-highlight', 'tint'),

  // Fields
  ...withParts('field-border', 'quiet'),

  // Type
  '--body-font',
  '--heading-font',
  '--heading-weight-medium',
  '--heading-weight-semibold',
  '--heading-weight-bold',
  '--heading-tracking',
  '--heading-size-adjust',
  '--button-weight',
  '--link-cue',
];

// --- Contrast ---------------------------------------------------------------

export { MAX_TINT_CHROMA, MIN_DISTANCE, MIN_STATE_CONTRAST } from './limits';

/** What the primary must not be mistaken for. */
export const DISTINCT_FROM_PRIMARY: readonly string[] = [
  '--success',
  '--warning',
  '--destructive',
  '--pick',
  '--ban',
  '--radiant',
  '--dire',
  '--turn',
  '--current-pick',
  '--draft-snake',
  '--draft-normal',
  '--draft-shuffle',
];

export type Layer = { token: string; alpha?: number };

export type ContrastPair = {
  /** Stable: the key of the pair in the floors fixture. */
  id: string;
  group: 'text' | 'tint' | 'label' | 'disabled' | 'non-text' | 'domain';
  fg: Layer;
  /** Bottom to top. The first is the opaque page, the rest the element. */
  on: readonly Layer[];
  /** Token holding a CSS filter that applies to the element and its label. */
  filter?: string;
  min: 3 | 4.5;
};

type Group = ContrastPair['group'];

/** `--token` or `--token/20` for 20% opacity. */
function layer(spec: string): Layer {
  const [token, percent] = spec.split('/');
  return percent ? { token, alpha: Number(percent) / 100 } : { token };
}

function pair(
  group: Group,
  fg: string,
  on: readonly string[],
  filter?: string,
): ContrastPair {
  return {
    id: `${group}: ${fg} on ${on.join(' + ')}${filter ? ` with ${filter}` : ''}`,
    group,
    fg: layer(fg),
    on: on.map(layer),
    ...(filter && { filter }),
    min: group === 'disabled' || group === 'non-text' ? 3 : 4.5,
  };
}

/** Every ink on every page surface, under an optional element. */
function grid(
  group: Group,
  inks: readonly string[],
  pages: readonly string[],
  element: readonly string[] = [],
  filter?: string,
): ContrastPair[] {
  return inks.flatMap((ink) =>
    pages.map((page) => pair(group, ink, [page, ...element], filter)),
  );
}

// --- Text -------------------------------------------------------------------

const TEXT_SURFACES = [
  '--background',
  '--card',
  '--popover',
  '--base-200',
  '--base-300',
  '--base-400',
  '--base-500',
  '--base-600',
];

const MAIN_TEXT = [
  '--foreground',
  '--foreground-strong',
  '--text-primary',
  '--text-secondary',
];

const TEXT: ContrastPair[] = [
  ...grid('text', ['--foreground-strong'], ['--base-800', '--base-950']),
  ...grid('text', MAIN_TEXT, ['--base-50', '--base-100', ...TEXT_SURFACES]),
  ...grid(
    'text',
    [
      '--base-content',
      '--muted-foreground',
      '--text-muted',
      '--primary',
      '--accent-ink',
      '--secondary-ink',
      '--secondary-ink-hover',
      '--interactive',
      '--success',
      '--warning',
      '--error',
      '--info',
      '--destructive',
      '--destructive-hover',
    ],
    TEXT_SURFACES,
  ),
  pair('text', '--card-foreground', ['--card']),
  pair('text', '--popover-foreground', ['--popover']),
  pair('text', '--muted-foreground', ['--muted']),
  pair('text', '--muted-foreground', ['--input']),
  pair('text', '--sidebar-foreground', ['--sidebar']),
  pair('text', '--sidebar-accent-foreground', ['--sidebar-accent']),
  ...['success', 'warning', 'error'].flatMap((status) => [
    pair('text', `--${status}-tint`, [`--${status}-surface`]),
    pair('text', '--foreground-strong', [`--${status}-surface`]),
  ]),
];

// --- Text on its own tint ---------------------------------------------------

const TINT_SURFACES = ['--background', '--card', '--base-300'];

const ownTint = (
  group: Group,
  tint: string,
  percents: readonly number[],
  ink = tint,
) =>
  percents.flatMap((n) => grid(group, [ink], TINT_SURFACES, [`${tint}/${n}`]));

const TINTS: ContrastPair[] = [
  '--primary',
  '--interactive',
  '--secondary-ink',
  '--destructive',
  '--error',
  '--info',
  '--success',
  '--warning',
]
  .flatMap((ink) => ownTint('tint', ink, [10, 15, 20]))
  .concat(
    ownTint('tint', '--warning', [5]),
    ownTint('tint', '--accent-ink', [20]),
    grid('tint', ['--error'], TINT_SURFACES, ['--error-strong-bg']),
  );

// --- Labels -----------------------------------------------------------------

const LABEL_SURFACES = ['--card', '--base-200'];
const HOVER_FILTER = '--primary-fill-hover-filter';

const label = (ink: string, element: readonly string[], filter?: string) =>
  grid('label', [ink], LABEL_SURFACES, element, filter);

/** A label on one colour at each opacity in use. */
const labelOn = (ink: string, fill: string, percents: readonly number[]) =>
  percents.flatMap((n) => label(ink, [n === 100 ? fill : `${fill}/${n}`]));

const LABELS: ContrastPair[] = [
  // Main action
  ...label('--primary-fill-foreground', ['--primary-fill']),
  ...label('--primary-fill-foreground', ['--primary-fill-end']),
  ...label('--primary-fill-foreground', ['--primary-fill-hover'], HOVER_FILTER),
  ...label(
    '--primary-fill-foreground',
    ['--primary-fill-hover-end'],
    HOVER_FILTER,
  ),

  // The phone's page menu: a select inside the main fill
  ...label('--primary-fill-foreground', [
    '--primary-fill',
    '--primary-fill-inset',
  ]),
  ...label('--primary-fill-foreground', [
    '--primary-fill-hover',
    '--primary-fill-inset-hover',
  ]),
  ...label('--primary-fill-muted', ['--primary-fill']),
  ...label('--primary-fill-muted', ['--primary-fill-end']),
  ...label('--primary-fill-muted', ['--primary-fill-hover'], HOVER_FILTER),
  ...label('--primary-fill-muted', ['--primary-fill-hover-end'], HOVER_FILTER),

  // Coloured buttons and badges
  ...labelOn('--fill-foreground', '--success-fill', [40, 45, 55, 60, 80, 95]),
  ...labelOn('--fill-foreground', '--warning-fill', [45, 60]),
  ...labelOn('--fill-foreground', '--interactive-fill', [55, 70]),
  ...labelOn('--fill-foreground', '--accent-fill', [75, 95, 100]),
  ...labelOn('--fill-foreground', '--selection-fill', [65, 80]),
  ...labelOn(
    '--fill-foreground',
    '--destructive-fill',
    [50, 60, 75, 80, 90, 100],
  ),
  ...label('--foreground', ['--destructive-fill']),
  ...label('--fill-foreground', ['--accent-fill-hover'], HOVER_FILTER),
  ...labelOn('--on-bright', '--warning', [80, 95]),

  // Solid shadcn surfaces
  ...labelOn('--primary-foreground', '--primary', [90, 100]),
  ...labelOn('--secondary-foreground', '--secondary', [80, 90, 100]),
  ...labelOn('--accent-foreground', '--accent', [50, 100]),
  ...labelOn('--success-foreground', '--success', [100]),
  ...labelOn('--warning-foreground', '--warning', [90, 100]),
  ...labelOn('--error-foreground', '--error', [100]),
  ...labelOn('--info-foreground', '--info', [80, 100]),
  ...labelOn('--foreground', '--input', [85]),
  ...labelOn('--accent-foreground', '--input', [95]),

  // Gradient buttons: drawn on <Button>, so hover shows the hover base
  ...label('--foreground', ['--brand-secondary-bg']),
  ...label('--foreground', [
    '--control-hover-base',
    '--brand-secondary-bg-hover',
  ]),
  ...label('--foreground', ['--brand-highlight-bg']),
  ...label('--foreground', [
    '--control-hover-base',
    '--brand-highlight-bg-hover',
  ]),
  ...label('--fill-foreground', ['--brand-edit-bg']),
  ...label('--fill-foreground', [
    '--control-hover-base',
    '--brand-edit-bg-hover',
  ]),
  ...label('--fill-foreground', ['--brand-error-action-bg']),
  ...label('--fill-foreground', [
    '--control-hover-base',
    '--brand-error-action-bg-hover',
  ]),
  ...label('--foreground', ['--brand-error-bg']),
  ...label(
    '--foreground',
    ['--control-hover-base', '--brand-error-bg-hover'],
    HOVER_FILTER,
  ),

  // Plain controls
  ...label('--foreground', ['--brand-control-bg']),
  ...label('--foreground', ['--brand-control-bg-hover']),
  ...label('--foreground', ['--brand-control-bg-open']),
  pair('label', '--foreground', ['--popover', '--brand-control-bg-hover']),
  pair('label', '--foreground-strong', [
    '--popover',
    '--brand-control-bg-checked',
  ]),
  ...grid(
    'label',
    ['--fill-foreground'],
    ['--background', '--card'],
    ['--brand-close-bg'],
  ),
  ...grid(
    'label',
    ['--fill-foreground'],
    ['--background', '--card'],
    ['--brand-close-bg-hover'],
  ),
  ...labelOn('--foreground', '--primary', [15, 25]),

  // White today, on something other than a page surface
  ...labelOn('--foreground-strong', '--primary', [20]),
  ...labelOn('--foreground-strong', '--secondary', [100]),
  ...label('--foreground-strong', ['--brand-bg']),
  ...label('--foreground-strong', ['--brand-error-bg']),
  ...label('--foreground-strong', ['--error-strong-bg']),

  // An error card inside an error panel
  ...grid('label', ['--foreground', '--foreground-strong'], LABEL_SURFACES, [
    '--brand-error-bg',
    '--error-strong-bg',
  ]),
];

const DISABLED: ContrastPair[] = grid(
  'disabled',
  ['--disabled-foreground', '--disabled-icon'],
  LABEL_SURFACES,
  ['--disabled-bg'],
);

// --- Edges, focus and icons -------------------------------------------------

const NON_TEXT: ContrastPair[] = [
  ...grid(
    'non-text',
    ['--focus-halo'],
    ['--background', '--card', '--popover', '--base-300'],
  ),
  ...grid(
    'non-text',
    [
      '--field-border',
      '--field-border-quiet',
      '--select-edge',
      '--select-edge-hover',
      '--select-edge-open',
    ],
    ['--card', '--popover'],
  ),
  // Domain colours that only ever fill an icon, a dot or a ring
  ...grid(
    'non-text',
    [
      '--captain',
      '--current-pick',
      '--live',
      '--medal-bronze',
      '--medal-silver',
      '--offline',
      '--online',
      '--role-owner',
      '--search-match',
    ],
    TINT_SURFACES,
  ),
];

// --- Domain colours ---------------------------------------------------------

const POSITIONS = ['carry', 'mid', 'offlane', 'soft-support', 'hard-support'];
const TIERS = [
  'herald',
  'guardian',
  'crusader',
  'archon',
  'legend',
  'ancient',
  'divine',
  'immortal',
];

/** Text on its own dark surface, solid and as it is thinned out in the app. */
const onSurface = (
  name: string,
  percents: readonly number[] = [],
  ink = `--${name}`,
) => [
  pair('domain', ink, [`--${name}-surface`]),
  ...percents.flatMap((n) =>
    grid('domain', [ink], TINT_SURFACES, [`--${name}-surface/${n}`]),
  ),
];

const DOMAIN: ContrastPair[] = [
  ...grid(
    'domain',
    [
      '--ban-ink',
      '--dire',
      '--discord-ink',
      '--draft-normal-ink',
      '--draft-shuffle-ink',
      '--draft-snake',
      '--medal-gold',
      '--pick',
      '--radiant',
      '--rank-ranked',
      '--rank-unranked',
      '--role-admin-ink',
      '--role-staff-ink',
      '--side-first',
      '--side-second',
      '--signup-tentative',
      '--stat-gold',
      '--stat-xp',
      '--turn',
    ],
    TINT_SURFACES,
  ),

  ...ownTint('domain', '--discord', [10, 20], '--discord-ink'),
  ...ownTint('domain', '--ban', [20], '--ban-ink'),
  ...ownTint('domain', '--pick', [20]),
  ...ownTint('domain', '--draft-normal', [15], '--draft-normal-ink'),
  ...ownTint('domain', '--draft-shuffle', [15], '--draft-shuffle-ink'),
  ...ownTint('domain', '--draft-snake', [15]),
  ...ownTint('domain', '--signup-tentative', [20]),
  ...TIERS.flatMap((tier) => [
    ...grid('domain', [`--tier-${tier}`], TINT_SURFACES),
    ...ownTint('domain', `--tier-${tier}`, [15]),
  ]),

  ...onSurface('radiant', [60]),
  ...onSurface('dire', [60]),
  ...onSurface('side-first', [60]),
  ...onSurface('side-second', [60]),
  ...onSurface('pick', [30, 60]),
  ...onSurface('ban', [60], '--ban-ink'),
  pair('domain', '--turn', ['--pick-surface']),
  pair('domain', '--turn', ['--ban-surface']),
  ...POSITIONS.flatMap((position) => [
    ...onSurface(`pos-${position}`),
    pair('domain', '--on-media', [`--pos-${position}-surface`]),
  ]),

  pair('domain', '--turn-foreground', ['--turn']),
  pair('domain', '--current-pick-foreground', ['--current-pick']),
  pair('domain', '--on-media', ['--role-admin']),
  pair('domain', '--on-media', ['--role-staff']),
  pair('domain', '--on-media', ['--live']),
  pair('domain', '--foreground', ['--discord']),
  pair('domain', '--base-950', ['--medal-gold']),
  pair('domain', '--base-950', ['--medal-silver']),
  pair('domain', '--medal-bronze-foreground', ['--medal-bronze']),
];

/** Every text, edge and icon colour with what it is drawn on. */
export const CONTRAST_PAIRS: readonly ContrastPair[] = [
  ...TEXT,
  ...TINTS,
  ...LABELS,
  ...DISABLED,
  ...NON_TEXT,
  ...DOMAIN,
];
