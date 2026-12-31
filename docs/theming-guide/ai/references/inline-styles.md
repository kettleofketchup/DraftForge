# Inline Styles & Hardcoded Values

DraftForge's brand is enforced through semantic tokens (`bg-base-900`, `text-foreground`, `text-success`) whose values each theme sets. Inline styles, raw Tailwind colors, fixed white or black text, and hardcoded gradients bypass the token layer and break in another theme. Block these in review. Which token fits which job: [themes.md](themes.md).

## Anti-patterns and Fixes

### `style={{ ... }}` for static styling

```tsx
// WRONG
<div style={{ background: '#020617', padding: '16px' }}>

// RIGHT
<div className="bg-base-950 p-4">
```

Acceptable only for dynamic computed values (`width: ${pct}%`, CSS variable injection). Static styling MUST be Tailwind. Exception: `[background-image:var(--brand-bg)]` on dialog surfaces (see [`THEMING-GUIDE.md` §"Brand Surface Background"](../../../THEMING-GUIDE.md#brand-surface-background-brandbg)).

### Raw palette classes

```tsx
// WRONG
<button className="bg-violet-500 text-white">
<div className="bg-slate-800 border border-slate-700">
// RIGHT
<PrimaryButton>...</PrimaryButton>
<div className="bg-base-800 border border-border">
```

See [`THEMING-GUIDE.md` §"Background Scale"](../../../THEMING-GUIDE.md#background-scale).

### White or black text

```tsx
// WRONG
<Badge className="bg-success/60 text-white">
// RIGHT
<Badge className="bg-success-fill/60 text-fill-foreground">
```

The replacement depends on what is under the text. See [`THEMING-GUIDE.md` §"Surface, Ink or Fill"](../../../THEMING-GUIDE.md#surface-ink-or-fill).

### Raw palette classes for a fixed meaning

```tsx
// WRONG
<span className={team === 'radiant' ? 'text-green-400' : 'text-red-400'}>
// RIGHT
<span className={team === 'radiant' ? 'text-radiant' : 'text-dire'}>
```

Team sides, pick/ban, the acting turn, draft styles, positions, roles, rank status,
placings, presence, GPM/XPM and Discord each have a domain token. Choose by meaning, not
by the lint's nearest-shade hint. See [`THEMING-GUIDE.md` §"Domain Colors"](../../../THEMING-GUIDE.md#domain-colors).

### Hand-rolled gradients

```tsx
// WRONG
<button className="bg-gradient-to-r from-violet-500 to-blue-500 hover:from-violet-400 hover:to-blue-400 text-white">

// RIGHT — import the constant
import { brandGradient } from '~/components/ui/buttons/styles';
<button className={brandGradient}>
// (or just use <PrimaryButton>)
```

Theme colors in `from-` / `via-` / `to-` (`from-primary/10 to-accent/10`) are the same mistake: a flat theme cannot switch them off. Use a constant from `~/components/ui/buttons/styles`, a `bg-brand-*` utility, or `[background-image:var(--brand-*-bg)]` on a surface. Hand-rolling is a `block`.

### Hardcoded hex / oklch in `className`

```tsx
// WRONG
<div className="bg-[#020617]">
<div className="text-[#7c3aed]">
<div className="ring-[oklch(0.541_0.251_293)]">

// RIGHT — use semantic tokens
<div className="bg-base-950">
<div className="text-primary">
<div className="ring-ring">
```

Color literals in `className` are `block`. An arbitrary value may only read a token: `[background-image:var(--brand-bg)]`, `[text-shadow:var(--label-shadow-soft)]`, `shadow-[0_0_8px_var(--glow-primary)]`.

### `space-x-*` / `space-y-*`

Use `flex` + `gap-*` instead. `space-*` doesn't honor RTL and breaks with conditional children.

### `w-N h-N` for square dimensions

Use `size-N` (or `<UserAvatar size="lg">`). Buttons use `size="icon-*"`, not either class.

### Button height overrides

Do not pass `h-*`, `min-h-*`, `max-h-*`, `size-*` or `p`/`py`/`pt`/`pb` to a button.
Choose a [`size`](../../../THEMING-GUIDE.md#button-sizing); `touch` owns mobile height.

### Conditional classes without `cn()`

Use `cn()` (clsx + tailwind-merge) from `~/lib/utils` — deduplicates conflicting classes when composing brand constants.

### Ad-hoc glow / shadow

Use `shadow-brand-glow`, `shadow-elevated` or `card-3d`. A one-off halo reads a glow token: `shadow-[0_0_8px_var(--glow-primary)]`. See [`THEMING-GUIDE.md` §"Gradients and Glow"](../../../THEMING-GUIDE.md#gradients-and-glow).

### Body text on a colored brand surface

Use the variant-matched readable constant — not `text-muted-foreground` (fades) and never a `text-shadow` outline on body copy (`block`).

| Constant | Use over |
|---|---|
| `brandReadableSuccess` | `brandSuccessBg`, emerald gradients |
| `brandReadableWarning` | warning surfaces, orange/amber gradients |
| `brandReadableDestructive` | destructive surfaces, red gradients |

All exported from `~/components/ui/buttons`.

### Inner panels on a colored dialog surface

Use `brandDialogPanel` (`bg-black/40 inset-ring inset-ring-white/10`) for any nested block (UserStrip, info cards, recap rows) rendered inside a colored brand dialog.

```tsx
import { brandDialogPanel } from '~/components/ui/buttons';
<UserStrip user={user} showBorder={false} className={brandDialogPanel} />
```

## Destructive dialog surface

`ConfirmDialog`'s destructive surface is `bg-error-surface/95 border-error/40`;
`<DeleteDialog>` inherits it. There is no sanctioned raw `bg-red-*` anymore: use
`bg-destructive-fill` under a label, `border-destructive` / `ring-destructive` for lines,
`bg-error-surface` for opaque error fills, and `bg-base-900/80` for recessed surfaces
inside the destructive dialog (see `DeleteDialog`'s Input).

## What's NOT an inline-style violation

- `style={{ width: `${pct}%` }}` for a computed progress bar.
- `style={{ '--row-h': `${rowH}px` }}` to feed a value into a CSS variable consumed by Tailwind utilities.
- An arbitrary property that reads a token, such as `[background-image:var(--brand-bg)]` on a surface.
- `dangerouslySetInnerHTML` for sanitized content (separate concern).

The rule: **static style → className with tokens**; dynamic numeric value → `style={{}}` is fine.
