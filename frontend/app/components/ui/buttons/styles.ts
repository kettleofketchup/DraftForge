/**
 * Shared button style constants — flat surfaces with a soft-shadow lift.
 */

// The theme's main action fill. An arbitrary property, so tailwind-merge keeps
// bg-primary under it; it names its image for `disabled:bg-disabled`, as the
// bg-brand-* utilities do.
export const brandGradient =
  '[--control-image:var(--brand-gradient)] [background-image:var(--brand-gradient)] hover:[background-image:var(--brand-gradient-hover)] hover:[filter:var(--primary-fill-hover-filter)] inset-ring inset-ring-primary-fill-border text-primary-fill-foreground';

// Shadow for labels and icons sitting on brand-gradient surfaces.
export const brandLabelOnGradient =
  '[text-shadow:var(--label-shadow)] [&_svg]:text-primary-fill-foreground [&_svg]:drop-shadow-[var(--icon-shadow)]';

// Brand secondary - supporting/contextual actions (subtle gradient + visible ring).
// Control outlines use inset-ring: an outer ring-1 paints outside the box and any
// overflow/scroll container clips it where the control touches the edge.
export const brandSecondary =
  'bg-brand-secondary hover:bg-brand-secondary-hover inset-ring inset-ring-secondary-edge text-foreground';

// The theme's surface overlay (--brand-bg). An arbitrary property, so tailwind-merge
// keeps a bg-{color} beside it (e.g. bg-background on dialogs). Applied by default to
// Dialog and AlertDialog content.
export const brandBg = '[background-image:var(--brand-bg)]';

// Glow plus a 1px inner-top highlight under the brand gradient (app.css).
export const brandGlowLift = 'shadow-brand-lift';

// Brand glow shadow - visible on dark backgrounds, matches brand gradient
// Defined as --shadow-brand-glow in @theme (app.css) for use with variants
export const brandGlow = 'shadow-brand-glow';

// Success surface for confirm dialogs and success containers (--brand-success-bg in
// the theme files). An arbitrary property, so tailwind-merge keeps a bg-{color} beside it.
export const brandSuccessBg = '[background-image:var(--brand-success-bg)]';

// Destructive / warning tints for confirm dialogs. Pair with an opaque
// bg-background; the tint alone is translucent.
export const brandDestructiveBg =
  '[background-image:var(--brand-destructive-bg)]';
export const brandWarningBg = '[background-image:var(--brand-warning-bg)]';

// Brand panel surface for content blocks placed *inside* a colored dialog
// (UserStrip, recap rows, etc.). Produces a darker, opaque-enough backdrop
// with a subtle hairline so the inner block reads as its own panel against
// the parent dialog's gradient — works on both lighter (success)
// and darker (destructive) surfaces. Compose via the caller's className
// so the inner component (e.g. <UserStrip>) merges via cn() / tailwind-merge.
export const brandDialogPanel = 'bg-black/40 inset-ring inset-ring-white/10';

// Brand body text on colored surfaces — tonal harmony per variant. Each
// constant is a near-white tinted toward its surface's hue family, with a
// medium weight for presence and a hair of letter-spacing for sub-pixel
// sharpness on top of gradients. Use inside ConfirmDialog/AlertDialog
// descriptions, success/warning callouts, and any body copy that sits on a
// branded surface where the muted-foreground default fades.
//
//  brandReadableSuccess     → over brandSuccessBg
//  brandReadableWarning     → over warning surfaces
//  brandReadableDestructive → over destructive surfaces
//
// The color uses Tailwind's `!` modifier because shadcn primitives like
// AlertDialogDescription apply their own `text-muted-foreground` via Radix
// Slot, which concatenates classNames (no tailwind-merge) — without `!` the
// two text-color rules collide in source order.
//
// Body copy only — never use these for headlines, and never pair with a
// text-shadow outline.
export const brandReadableSuccess =
  '!text-success-tint font-medium tracking-[0.005em]';
export const brandReadableWarning =
  '!text-warning-tint font-medium tracking-[0.005em]';
export const brandReadableDestructive =
  '!text-error-tint font-medium tracking-[0.005em]';

// Edit affordances. Used by <EditButton> / <EditIconButton> so edits stand out
// without competing with the primary CTA.
export const brandToxic =
  'bg-brand-edit hover:bg-brand-edit-hover text-fill-foreground';
export const brandToxicGlowLift = 'shadow-success/5';

// Tints for error containers.
export const brandErrorBg = 'bg-brand-error border border-error/20';
export const brandErrorCard = 'bg-error-strong-bg border border-error/15';
// Interactive error elements (buttons, close icons).
export const brandErrorPrimary =
  'bg-brand-error-action hover:bg-brand-error-action-hover text-fill-foreground';

// Dark drop shadow. Its tint also covers the highlight of `brandGlowLift`.
export const darkShadow =
  'shadow-lg shadow-black/30 [--button-highlight:var(--button-highlight-tint)]';

// Base button lift — flat by design. The old chunky bevel
// (`border-b-4 active:border-b-0 active:translate-y-1` plus per-variant
// `border-b-<color>` accents) was removed so action buttons read clean and
// consistent — no mix of bevelled and flat across a footer. A soft drop
// shadow keeps the surface separated from the dialog; press feedback comes
// from <Button>'s `active:scale-[0.95]` and hover growth from its btn-surface
// (button.tsx, app.css), which stays inside the clip host's room.
export const buttonLift = `${darkShadow} transition-all duration-75`;

// Disabled state styling - removes lift and uses muted colors
export const buttonDisabled =
  'disabled:shadow-none disabled:bg-disabled disabled:text-disabled-foreground disabled:cursor-not-allowed disabled:opacity-(--disabled-opacity)';

// Disabled brand-gradient buttons: drop the gradient for a muted surface so the
// label stays legible.
export const brandGradientDisabled =
  'disabled:bg-none disabled:bg-base-200 disabled:text-muted-foreground disabled:opacity-100 disabled:shadow-none disabled:inset-ring disabled:inset-ring-border disabled:[text-shadow:none] disabled:[&_svg]:text-muted-foreground disabled:[&_svg]:drop-shadow-none';

// The same look for a busy button that uses aria-disabled to keep keyboard focus.
// Such a button still hovers, so the hover filter goes too.
export const brandAriaDisabled =
  'aria-disabled:cursor-not-allowed aria-disabled:bg-none aria-disabled:bg-base-200 aria-disabled:text-muted-foreground aria-disabled:opacity-100 aria-disabled:shadow-none aria-disabled:inset-ring aria-disabled:inset-ring-border aria-disabled:[filter:none] aria-disabled:[text-shadow:none] aria-disabled:[&_svg]:text-muted-foreground aria-disabled:[&_svg]:drop-shadow-none';

// Icon styling to ensure icons inherit text color
export const iconOnFill =
  '[&_svg]:text-current [&_svg]:drop-shadow-[var(--icon-shadow-soft)]';
const iconMuted =
  'disabled:[&_svg]:text-disabled-foreground disabled:[&_svg]:drop-shadow-none';

// Brand secondary with soft-shadow lift
export const brandSecondaryLift = `${buttonLift} ${buttonDisabled} ${brandSecondary}`;

// Neutral opaque - gray/slate for cancel buttons on colored dialog backgrounds
export const brandNeutralOpaque =
  'bg-base-100 border border-muted-foreground/20 text-foreground hover:bg-base-50';
export const brandNeutralOpaqueLift = `${buttonLift} ${buttonDisabled} ${brandNeutralOpaque}`;

// Variant-specific styles (flat fill + lift) with disabled state
export const brandButtonVariants = {
  destructive: `${buttonLift} ${buttonDisabled} ${iconOnFill} ${iconMuted} bg-destructive-fill text-fill-foreground hover:bg-destructive-fill/90 shadow-destructive/25`,
  warning: `${buttonLift} ${buttonDisabled} ${iconMuted} [&_svg]:text-warning-foreground bg-warning text-warning-foreground hover:bg-warning/90 shadow-warning/20`,
  success: `${buttonLift} ${buttonDisabled} ${iconOnFill} ${iconMuted} ${brandGradient} ${brandGlowLift} ${brandGradientDisabled}`,
  primary: `${buttonLift} ${buttonDisabled} bg-primary text-primary-foreground hover:bg-primary/90`,
  secondary: `${brandSecondaryLift}`,
  outline: `${buttonLift} ${buttonDisabled}`,
  edit: `${buttonLift} ${buttonDisabled} ${iconOnFill} ${iconMuted} ${brandToxic} ${brandToxicGlowLift}`,
  nav: `${buttonLift} ${buttonDisabled} ${iconOnFill} ${iconMuted} bg-accent-fill hover:bg-accent-fill-hover text-fill-foreground hover:[filter:var(--primary-fill-hover-filter)] shadow-accent/30`,
} as const;

export type BrandButtonVariant = keyof typeof brandButtonVariants;
