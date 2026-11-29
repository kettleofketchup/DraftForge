/**
 * Shared button style constants — flat surfaces with a soft-shadow lift.
 */

// Brand gradient - single source of truth for primary action buttons
export const brandGradient =
  '[background-image:var(--brand-gradient)] hover:brightness-110 text-white';

// Stroke + halo + cyan glow for labels sitting on brand-gradient surfaces.
export const brandLabelOnGradient =
  '[text-shadow:_0_1px_0_rgba(0,0,0,0.85),_0_2px_3px_rgba(0,0,0,0.5),_0_0_10px_var(--glow-cyan)] [&_svg]:text-white [&_svg]:drop-shadow-[0_1px_0_rgba(0,0,0,0.65)]';

// Brand secondary - supporting/contextual actions (subtle gradient + visible ring).
// Control outlines use inset-ring: an outer ring-1 paints outside the box and any
// overflow/scroll container clips it where the control touches the edge.
export const brandSecondary =
  'bg-gradient-to-r from-selection/30 to-accent/25 inset-ring inset-ring-primary/70 text-foreground hover:from-selection/40 hover:to-accent/40';

// Brand surface background - subtle purple gradient overlay matching homepage.
// Defined as --brand-bg in :root (app.css). Uses arbitrary property [background-image:...]
// instead of bg-gradient-to-* so tailwind-merge doesn't strip coexisting bg-{color} classes
// (e.g. bg-background on dialogs). Applied by default to Dialog and AlertDialog content.
export const brandBg = '[background-image:var(--brand-bg)]';

// Brand glow lift for the violet→blue gradient — a brand-violet drop shadow
// plus a subtle 1px inner-top highlight that reads as "lit from above",
// giving the brand primary a neon-cyber lift without any bevel.
export const brandGlowLift =
  'shadow-[0_8px_20px_-8px_var(--glow-violet),inset_0_1px_0_rgba(255,255,255,0.18)]';

// Brand glow shadow - visible on dark backgrounds, matches brand gradient
// Defined as --shadow-brand-glow in @theme (app.css) for use with variants
export const brandGlow = 'shadow-brand-glow';

// Brand success surface - emerald-to-violet gradient for confirm dialogs and success containers.
// Defined as --brand-success-bg in @theme (app.css). Uses arbitrary property to avoid
// tailwind-merge conflicts with bg-* (background-color).
export const brandSuccessBg = '[background-image:var(--brand-success-bg)]';

// Destructive / warning tints for confirm dialogs. Pair with an opaque
// bg-background; the tint alone is translucent.
export const brandDestructiveBg =
  '[background-image:var(--brand-destructive-bg)]';
export const brandWarningBg = '[background-image:var(--brand-warning-bg)]';

// Brand panel surface for content blocks placed *inside* a colored dialog
// (UserStrip, recap rows, etc.). Produces a darker, opaque-enough backdrop
// with a subtle hairline so the inner block reads as its own panel against
// the parent dialog's gradient — works on both lighter (success/emerald)
// and darker (destructive/red) surfaces. Compose via the caller's className
// so the inner component (e.g. <UserStrip>) merges via cn() / tailwind-merge.
export const brandDialogPanel = 'bg-black/40 inset-ring inset-ring-white/10';

// Brand body text on colored surfaces — tonal harmony per variant. Each
// constant is a near-white tinted toward its surface's hue family, with a
// medium weight for presence and a hair of letter-spacing for sub-pixel
// sharpness on top of gradients. Use inside ConfirmDialog/AlertDialog
// descriptions, success/warning callouts, and any body copy that sits on a
// branded surface where the muted-foreground default fades.
//
//  brandReadableSuccess     → over brandSuccessBg / emerald gradients
//  brandReadableWarning     → over warning / orange gradients
//  brandReadableDestructive → over destructive / red gradients
//
// The color uses Tailwind's `!` modifier because shadcn primitives like
// AlertDialogDescription apply their own `text-muted-foreground` via Radix
// Slot, which concatenates classNames (no tailwind-merge) — without `!` the
// two text-color rules collide in source order.
//
// Body copy only — never use these for headlines, and never pair with a
// text-shadow outline (use `text-outline-black` on display type instead).
export const brandReadableSuccess =
  '!text-success-tint font-medium tracking-[0.005em]';
export const brandReadableWarning =
  '!text-warning-tint font-medium tracking-[0.005em]';
export const brandReadableDestructive =
  '!text-error-tint font-medium tracking-[0.005em]';

// Brand highlight - success-to-selection gradient for featured info (org links, stats, callouts).
export const brandHighlight =
  'bg-gradient-to-r from-success/15 to-selection/20 border border-success/20 hover:from-success/20 hover:to-selection/30';
export const brandHighlightText =
  'bg-gradient-to-r from-success to-primary bg-clip-text text-transparent';

// Brand toxic - selection-to-success gradient for edit affordances, from the
// same tokens as `brandHighlight` but stronger. Used by <EditButton> /
// <EditIconButton> so edits stand out without competing with the primary CTA.
export const brandToxic =
  'bg-gradient-to-br from-selection/80 via-success/40 to-success/55 hover:from-selection/90 hover:via-success/55 hover:to-success/70 text-white';
export const brandToxicGlowLift = 'shadow-success/5';

// Brand error surfaces - error-to-selection tints for error containers.
export const brandErrorBg =
  'bg-gradient-to-r from-error/20 to-selection/20 border border-error/20';
export const brandErrorCard = 'bg-error/30 border border-error/15';
// Brand error primary - lighter red for interactive error elements (buttons, close icons)
export const brandErrorPrimary =
  'bg-gradient-to-r from-destructive/60 to-selection/40 hover:from-destructive/70 hover:to-selection/50 text-white';

// Base button lift — flat by design. The old chunky bevel
// (`border-b-4 active:border-b-0 active:translate-y-1` plus per-variant
// `border-b-<color>` accents) was removed so action buttons read clean and
// consistent — no mix of bevelled and flat across a footer. A soft drop
// shadow keeps the surface separated from the dialog; press feedback comes
// from <Button>'s `active:scale-[0.95]` (button.tsx). Hover never scales: it
// would paint past the box and a scroll viewport would cut a flush button.
export const buttonLift =
  'shadow-lg shadow-black/30 transition-all duration-75';

// Disabled state styling - removes lift and uses muted colors
export const buttonDisabled =
  'disabled:shadow-none disabled:bg-muted-foreground disabled:text-base-50 disabled:cursor-not-allowed disabled:opacity-70';

// Disabled brand-gradient buttons: drop the gradient for a muted surface so the
// label stays legible instead of dark text on violet.
export const brandGradientDisabled =
  'disabled:bg-none disabled:bg-base-200 disabled:text-muted-foreground disabled:opacity-100 disabled:shadow-none disabled:inset-ring disabled:inset-ring-border disabled:[text-shadow:none] disabled:[&_svg]:text-muted-foreground disabled:[&_svg]:drop-shadow-none';

// Icon styling to ensure icons inherit text color
const iconWhite =
  '[&_svg]:text-white [&_svg]:drop-shadow-[1px_1px_1px_rgba(0,0,0,0.5)]';
const iconMuted =
  'disabled:[&_svg]:text-base-50 disabled:[&_svg]:drop-shadow-none';

// Brand secondary opaque - for use on colored backgrounds (dialogs) where translucency bleeds
export const brandSecondaryOpaque =
  'bg-selection-surface border border-primary/30 text-foreground hover:brightness-125';

// Brand secondary with soft-shadow lift
export const brandSecondaryLift = `${buttonLift} ${buttonDisabled} ${brandSecondary}`;

// Brand secondary opaque with soft-shadow lift (for colored dialog backgrounds)
export const brandSecondaryOpaqueLift = `${buttonLift} ${buttonDisabled} ${brandSecondaryOpaque}`;

// Neutral opaque - gray/slate for cancel buttons on colored dialog backgrounds
export const brandNeutralOpaque =
  'bg-base-100 border border-muted-foreground/20 text-foreground hover:bg-base-50';
export const brandNeutralOpaqueLift = `${buttonLift} ${buttonDisabled} ${brandNeutralOpaque}`;

// Variant-specific styles (flat fill + lift) with disabled state
export const brandButtonVariants = {
  destructive: `${buttonLift} ${buttonDisabled} ${iconWhite} ${iconMuted} bg-destructive text-white hover:bg-destructive/90 shadow-destructive/25`,
  warning: `${buttonLift} ${buttonDisabled} ${iconMuted} [&_svg]:text-warning-foreground bg-warning text-warning-foreground hover:bg-warning/90 shadow-warning/20`,
  success: `${buttonLift} ${buttonDisabled} ${iconWhite} ${iconMuted} ${brandGradient} ${brandGlowLift} ${brandGradientDisabled}`,
  primary: `${buttonLift} ${buttonDisabled} bg-primary text-primary-foreground hover:bg-primary/90`,
  secondary: `${brandSecondaryLift}`,
  outline: `${buttonLift} ${buttonDisabled}`,
  edit: `${buttonLift} ${buttonDisabled} ${iconWhite} ${iconMuted} ${brandToxic} ${brandToxicGlowLift}`,
  nav: `${buttonLift} ${buttonDisabled} ${iconWhite} ${iconMuted} bg-accent text-white hover:brightness-110 shadow-accent/30`,
} as const;

export type BrandButtonVariant = keyof typeof brandButtonVariants;
