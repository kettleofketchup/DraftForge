# DraftForge Theming Guide

## Theme Overview

**Visual Vibe**: Neon Cyber Esports | Dota-style Draft UI | Dark Mode First

This theme uses a violet/indigo primary palette with cyan accents for an esports-focused, competitive gaming aesthetic.

**Location**: `frontend/app/app.css`

---

## Color Palette

### Primary (Brand) - Violet-to-Blue Gradient

| Token | Tailwind Classes | Usage |
|-------|-----------------|-------|
| `--primary` | `bg-primary` (violet-400 dark) | Base brand color: focus rings, links, badges |
| `brandGradient` | `[background-image:var(--brand-gradient)] hover:brightness-110 text-white` | Primary CTA buttons |
| `brandSecondary` | `bg-gradient-to-r from-selection/30 to-accent/25 inset-ring inset-ring-primary/70 text-foreground hover:from-selection/40 hover:to-accent/40` | Supporting/contextual actions |

Primary CTA buttons use the brand gradient via `<PrimaryButton>`, not flat `bg-primary`. The `--primary` CSS variable remains the base brand color for non-button contexts.

```tsx
// Primary CTA (brand gradient, flat soft-shadow lift)
<PrimaryButton>Create Tournament</PrimaryButton>

// Secondary brand action (violet gradient + ring outline)
<SecondaryButton>Edit Settings</SecondaryButton>
```

### Secondary - Indigo

| Variable | Tailwind | Usage |
|----------|----------|-------|
| `--secondary` | indigo-500 | Links, tabs, secondary actions |
| `--secondary-hover` | indigo-600 | Hover states |

```tsx
<a className="text-secondary hover:text-secondary-hover">Link</a>
```

### Accent - Sky/Cyan (Esports Flair)

| Variable | Tailwind | Usage |
|----------|----------|-------|
| `--accent` | sky-400 | Success glow, emphasis |
| `--interactive` | cyan-400 | Interactive elements, hover effects |

```tsx
<span className="text-accent">Featured</span>
<button className="hover:bg-interactive">Hover me</button>
```

---

## Background Scale (Slate)

| Class | Value | Usage |
|-------|-------|-------|
| `bg-base-950` | slate-950 | Deepest background |
| `bg-base-900` | slate-900+ | Page backgrounds |
| `bg-base-800` | slate-800 | Section backgrounds |
| `bg-base-700` | | Recessed panels |
| `bg-base-600` | | Deep cards |
| `bg-base-500` | slate-900 | Cards, elevated surfaces |
| `bg-base-400` | | Hover backgrounds |
| `bg-base-300` | slate-800 | Containers, modals |
| `bg-base-200` | | Cards, dropdowns |
| `bg-base-100` | slate-700 | Navbar, elevated elements |
| `bg-base-50` | | Brightest elevated surface |

**Dark Mode Logic**: Lower numbers = brighter (elevated), higher numbers = darker (recessed)

---

## Text Colors

| Class | Value | Usage |
|-------|-------|-------|
| `text-foreground` | slate-100 | Primary text |
| `text-text-secondary` | slate-300 | Secondary text, subtitles |
| `text-muted-foreground` | slate-400 | Muted/tertiary text |
| `text-link` | indigo-500 | Links |

---

## Status Colors (Intentional Accents)

Use accents **intentionally** - don't scatter random colors.

| Status | Color | Class | Usage |
|--------|-------|-------|-------|
| Success | emerald-400 | `text-success`, `bg-success` | Match won, completed |
| Warning | amber-400 | `text-warning`, `bg-warning` | Achievements, rankings |
| Error (text/badges) | rose-500 | `text-error`, `bg-destructive` | Inline errors, delete buttons |
| Error (surfaces) | `error`/`selection` tints | `brandErrorBg` | Error containers — muted wine gradient |
| Error (cards) | `error`/30 | `brandErrorCard` | Error cards within containers |
| Info | sky-400 | `text-info`, `bg-info` | Informational callouts |
| Selection | violet-500 | `bg-selection` | Selected items |

```tsx
// Status examples
<span className="text-success">Match Won</span>
<span className="text-warning">1st Place</span>
<span className="text-error">Connection Lost</span>
<Badge className="bg-info">New Feature</Badge>
```

> **Error surfaces** keep their deep wine look with low-opacity `error` and `selection` tints (`brandErrorBg`, `brandErrorCard`). Where a surface must be opaque (dialogs, toasts), use `bg-error-surface` / `bg-warning-surface` / `bg-success-surface` (see Domain Colors).

---

## Domain Colors

Some colors carry a fixed meaning: Radiant is always the same green, a ban is always
the same red, carry always has the same badge. Each of those meanings has its own token
in the "Domain colors" `:root` block of `frontend/app/app.css`, so changing one is a
one-line edit and every page follows it.

Pick a token by **meaning**, not by shade. `pick` and `radiant` share a value today but
are separate tokens, so either can change without touching the other. The
`shadcn/no-raw-colors` "nearest theme tokens" hint matches shade only. It may offer
`bg-live` for an error badge, which is the wrong meaning.

Accents are text, border, ring and icon colors. `-surface` tokens are dark fills that go
behind an accent. Use opacity modifiers for tints (`bg-radiant-surface/60`,
`border-ban/40`) rather than adding a token per shade.

| Group | Tokens | Use for | Replaces |
|-------|--------|---------|----------|
| Team sides | `radiant`, `radiant-surface`, `dire`, `dire-surface` | Radiant/Dire labels, team panels, stat rows, side borders | `green-*` / `red-*` keyed on `team === 'radiant'` or `is_radiant` |
| Game-neutral sides | `side-first`, `side-first-surface`, `side-second`, `side-second-surface` | Side labels and panels for games without Radiant/Dire (Deadlock hero draft) | Reusing `radiant`/`dire` for non-Dota sides |
| Draft actions | `pick`, `pick-surface`, `ban`, `ban-surface` | Hero pick/ban slots, toasts, history, grid tints; team-draft "picked" | `green-*` / `red-*` keyed on `isPick`, `isBan`, `currentAction` |
| Draft turn | `turn`, `turn-foreground` | Hero draft: the slot acting now | `yellow-400` active slot |
| Team draft current pick | `current-pick`, `current-pick-foreground` | Team draft: the pick, captain or "your turn" acting now (green, unlike hero draft's yellow) | `green-500`/`green-600`/`green-800`/`green-900` current pick |
| Draft styles | `draft-snake`, `draft-normal`, `draft-shuffle` | Draft style cards and labels | `green`/`orange`/`purple` `-100`/`-600`/`-800` chips |
| Positions | `pos-carry`, `pos-mid`, `pos-offlane`, `pos-soft-support`, `pos-hard-support`, each with `-surface` | Position badges, tooltips and the position SVG icons (`fill-pos-*`) | `rose`/`cyan`/`emerald`/`violet`/`indigo` `-200`/`-800`/`-900`, icon hex fills |
| Site roles | `role-owner`, `role-admin`, `role-staff` | Owner/Admin/Staff badges and icons | `yellow-500` crown, `red-600`/`700` admin, `blue-600`/`700` staff |
| Rank status | `rank-ranked`, `rank-unranked` | Dota rank-status badges (active/previous vs never ranked) | `amber-300` / `blue-300` outline badges |
| Dota rank medals | `tier-herald`, `tier-guardian`, `tier-crusader`, `tier-archon`, `tier-legend`, `tier-ancient`, `tier-divine`, `tier-immortal` | Medal badges: `bg-tier-x/15 text-tier-x border-tier-x/30` | `zinc`/`amber`/`lime`/`sky`/`violet`/`red`/`cyan`/`yellow` medal maps |
| Hero attributes | `attr-str`, `attr-agi`, `attr-int`, `attr-all` | Attribute headers and tints in the hero grid | `red`/`green`/`blue`/`yellow` `-900/40` |
| Bracket sections | `bracket-losers`, `bracket-grand-finals`, `bracket-swiss` | Section and header tints for non-winners brackets (surfaces) | `red`/`purple`/`blue` `-900`/`-950` tints |
| Signup status | `signup-tentative` | The Maybe (tentative) badge; other statuses use `info`/`warning`/`primary`/`success`/`error` | `violet-300`/`-500` |
| Placings | `medal-gold`, `medal-silver`, `medal-bronze` | 1st/2nd/3rd, trophies | `yellow-500`, `gray-400`, `amber-700` |
| Presence | `online`, `offline`, `live` | Online dots, draft connection state, live match badges | `green-500` / `gray-400`/`500` / `red-500` dots |
| Match stats | `stat-gold`, `stat-xp` | GPM and XPM numbers | `yellow-400`, `blue-400` |
| Captains | `captain` | Captain names and the captain avatar ring | `yellow-400`/`yellow-500` |
| Search match | `search-match` | Heroes or rows matching the current search | `green-400`/`green-600` highlight |
| Opaque status surfaces | `success-surface`, `warning-surface`, `error-surface`, `selection-surface` | Dialog and toast fills that must not let the page bleed through | `green-950`/`orange-950`/`red-950`/`violet-950` |
| Text on status surfaces | `success-tint`, `warning-tint`, `error-tint` | Near-white body text on those surfaces (`brandReadable*`) | `emerald-50`/`orange-50`/`rose-50` |
| Destructive hover | `destructive-hover` | Lighter hover for destructive text and icons | `red-400` |
| Third-party | `discord` | Discord buttons and links | `indigo-*` on Discord actions |

```tsx
// Team panel header
<div className={cn(team === 'radiant' ? 'bg-radiant-surface/60' : 'bg-dire-surface/60')}>
  <span className={team === 'radiant' ? 'text-radiant' : 'text-dire'}>{label}</span>
</div>

// Ban slot
<div className="border-ban/40 bg-ban-surface/60 text-ban">BAN</div>

// Position badge and icon
<Badge className="bg-pos-carry-surface text-pos-carry">Carry</Badge>
<path className="fill-pos-carry" d="..." />
```

### Generic meanings use existing tokens

Not everything needs a domain token. Map these to the tokens above them in this guide:

| Meaning | Token | Typical raw class today |
|---------|-------|-------------------------|
| Match won, positive delta, approved, verified | `success` | `text-green-500`, `bg-green-600` |
| Paused, pending, caution banner | `warning` | `yellow-*`, `amber-*` banners |
| Failed to load, rejected, negative delta, clock running out | `error` / `destructive` | `text-red-500`, `bg-red-600/30` |
| Tips and informational callouts | `info` | `blue-50`/`blue-950` panels |
| Neutral text, borders and surfaces | `muted-foreground`, `border`, `base-*`, `card`, `popover` | `gray-*`, `slate-*`, `neutral-*` |
| Brand gradients, selection, focus | `primary`, `selection`, `glow-violet`, brand constants | `violet-*` / `blue-*` gradients |
| Two-series comparisons | `chart-1` ... `chart-5` | `blue-500` vs `orange-500` bars |

If a meaning fits neither table, add a domain token (raw value in the "Domain colors"
block, `--color-*` mapping in `@theme inline`, a row above) rather than a raw class.

---

## Gradient Utilities

### Button Gradients

```tsx
// Standard button gradient (violet to indigo)
<button className="gradient-button">Action</button>

// Glow button gradient (purple-violet-indigo)
<button className="gradient-button-glow">Premium Action</button>
```

### Background Gradients

```tsx
// Subtle page gradient (slate-950 to slate-900)
<div className="gradient-bg-subtle min-h-screen">

// Hero banner with violet glow
<section className="gradient-hero">
```

### Glow Effects

```tsx
// Radial glow backgrounds
<div className="gradient-glow-violet">  {/* Violet glow */}
<div className="gradient-glow-cyan">    {/* Cyan glow */}

// Card hover glow
<div className="glow-hover">Card with hover glow</div>

// Neon border
<div className="border border-glow">Glowing border</div>
```

### Text Glow

```tsx
<h1 className="text-glow">Glowing Text</h1>
<h1 className="text-glow-violet">Violet Glow</h1>
<h1 className="text-glow-cyan">Cyan Glow</h1>
```

---

## Brand Button System

### Style Constants

All brand style constants are exported from `~/components/ui/buttons`:

| Constant | Tailwind Classes | Usage |
|----------|-----------------|-------|
| `brandGradient` | `[background-image:var(--brand-gradient)] hover:brightness-110 text-white` | Primary CTA color |
| `brandSecondary` | `bg-gradient-to-r from-selection/30 to-accent/25 inset-ring inset-ring-primary/70 text-foreground hover:from-selection/40 hover:to-accent/40` | Supporting actions |
| `brandErrorBg` | `bg-gradient-to-r from-error/20 to-selection/20 border border-error/20` | Error container surfaces |
| `brandErrorCard` | `bg-error/30 border border-error/15` | Error cards |
| `brandSuccessBg` | `[background-image:var(--brand-success-bg)]` | Success dialog surfaces (confirm dialogs) |
| `brandSecondaryOpaque` | `bg-selection-surface border border-primary/30 text-foreground hover:brightness-125` | Secondary on colored backgrounds (dialogs) |
| `brandBg` | `[background-image:var(--brand-bg)]` | Subtle surface background (default on dialogs) |
| `brandGlow` | `shadow-brand-glow` | Brand glow shadow |
| `brandToxic` | `bg-gradient-to-br from-selection/80 via-success/40 to-success/55 hover:from-selection/90 hover:via-success/55 hover:to-success/70 text-white` | Cyberpunk "toxic ooze" edit affordance — selection → success diagonal blend (same palette family as `brandHighlight`, deeper and smoothly mixed). Used by `<EditButton>` / `<EditIconButton>`. |
| `brandToxicGlowLift` | `shadow-success/5` | Success-token shadow tint for the toxic gradient (`<EditButton>`). |
| `buttonLift` | `shadow-lg shadow-black/30 transition-all duration-75` | The flat soft-shadow lift shared by every brand button — see [Button Lift](#button-lift-flat). |
| `brandGlowLift` | `shadow-[0_8px_20px_-8px_var(--glow-violet),inset_0_1px_0_rgba(255,255,255,0.18)]` | Brand-violet glow + inset top highlight for the gradient primary. |

### Brand Surface Background (`brandBg`)

All `Dialog` and `AlertDialog` content areas automatically include the `brandBg` gradient overlay. This provides a subtle violet-to-accent gradient on top of the solid `bg-background` base color.

**Why CSS variables?** `brandBg` uses `[background-image:var(--brand-bg)]` instead of Tailwind's `bg-gradient-to-*` utilities. This is critical because `tailwind-merge` treats `bg-gradient-to-*` and `bg-{color}` as the same CSS group — so a gradient would silently strip `bg-background` from the dialog, making it translucent. Using the arbitrary property `[background-image:...]` sets only `background-image` (the gradient overlay) without touching `background-color`, so both coexist.

The same pattern is used by `brandSuccessBg` for success dialog surfaces.

```tsx
// brandBg is automatic on Dialog/AlertDialog — no extra class needed
<DialogContent>...</DialogContent>

// For custom surfaces, import and apply manually
import { brandBg } from '~/components/ui/buttons/styles';
<div className={cn("bg-background", brandBg)}>Branded surface</div>
```

### Dialog Widths

The bare shadcn `DialogContent` and `AlertDialogContent` default to `sm:max-w-lg` (32rem). Canonical **decision dialogs** use `ConfirmDialog` (or `DeleteDialog`), which narrows that to `sm:max-w-md` (28rem). **Form-heavy modals** with multiple sections need `sm:max-w-2xl` so fields do not wrap awkwardly or spawn a horizontal scrollbar.

| Dialog kind | Width | Examples |
|---|---|---|
| Form-heavy (edit/signup/create with multiple sections) | `sm:max-w-2xl` | `EditProfileModal`, `EventSignupModal`, `CreateEventModal` |
| Decision (single question, two buttons; or typed-name gate) | `sm:max-w-md`, owned by the wrapper | `ConfirmDialog`, `DeleteDialog` |
| Wide picker / table / chart (rare) | `sm:max-w-3xl`+ with a justification comment | bracket pickers, large team rosters |

```tsx
// Form-heavy modal — bump to max-w-2xl
<DialogContent className="flex max-h-[90vh] flex-col overflow-hidden sm:max-w-2xl">...</DialogContent>

// Decision dialog — the wrapper owns its width, buttons and keyboard shortcuts
<ConfirmDialog open={open} onOpenChange={setOpen} title="Continue?"
  description="Confirm this change." onConfirm={confirm} />
```

**Scrollable body.** When a form-heavy modal's content exceeds `max-h-[90vh]`, use `<ScrollArea>` from `~/components/ui/scroll-area`, not raw `overflow-y-auto`. The shadcn `ScrollArea` wraps the content in a Radix Viewport with a brand-styled thin scrollbar that matches the rest of the app; the chunky OS-default scrollbar inside an otherwise-themed dialog reads as visual drift.

```tsx
// Inside DialogContent, when the body scrolls:
<ScrollArea className="flex-1 min-h-0 -mx-6" viewportProps={{ className: 'px-6' }}>
  <div className="flex flex-col gap-4 pb-4">…</div>
</ScrollArea>
```

The root's `-mx-6` cancels the dialog's `p-6`; put `px-6` on the viewport via `viewportProps` so controls keep their focus-ring room and the scrollbar sits flush against the edge.

See [`theming-guide/ai/references/scrollbars-dialogs.md`](theming-guide/ai/references/scrollbars-dialogs.md) for the full ScrollArea-inside-Dialog contract (the `overflow-hidden` rule, why Radix Viewport's `size-full` needs a definite parent height, and how to verify the dialog actually clips).

### Button Lift (Flat)

Brand buttons are **flat by design** — a soft drop shadow lifts them off the
dialog surface, and press feedback comes from the base `<Button>`'s
`active:scale-[0.95]`. The old chunky bevel (`border-b-4` + `active:translate-y`,
plus per-variant `border-b-<color>` accents) was removed: a footer that mixed
bevelled and flat buttons read as inconsistent.

```tsx
// Flat brand button with a soft-shadow lift (default)
<PrimaryButton>Create</PrimaryButton>
```

The lift lives in `buttonLift` (`shadow-lg shadow-black/30`) and the muted
disabled treatment in `buttonDisabled`; the gradient primary adds `brandGlowLift`
(violet glow + inset highlight). The `depth` prop is retained for backwards
compatibility but only toggles the soft shadow now — there is no bevel.

**Hover grows the surface, not the button.** `<Button>` (`ui/button.tsx`)
carries `btn-surface` (`app.css`): a `::after` clone of the button's own
background, border and shadow that grows up to 3px per side on hover (less on
small buttons) while the box and label stay put, so the text stays sharp and
nothing reflows. `lib/buttonSurface.ts` sizes it on `pointerover`, one listener
for the document, clamped to the room left inside the nearest clip host and the
viewport, so a flush button grows only away from the edge it touches. Scroll
bodies keep their 4px `scroll-gutter`/`px-1` room for it. Never put a hover
`scale-*` on a button: a percentage scale paints a wide button 9px past its box
and a scroll viewport cuts it (the `layout` project's `sweepRings` reports a
`hover` ring finding, `::after` surfaces included). Press feedback is
`active:scale-[0.95]`, which shrinks and never clips.

The caller's `className` merges last (via `cn`/tailwind-merge), so a call site
overrides any interaction class with a plain class (`active:scale-100`,
`transition-colors`); never reach for the `!` important modifier.

**Keyboard shortcuts.** Pass `hotkey="1"` (or `"↵"`, `"⌫"`) to any `<Button>` or brand wrapper. The base `<Button>` draws a keycap badge on the top-left corner as a `::before` pseudo-element. Because the badge is not a child, toggling `hotkey` (a roll call row only shows it on the selected row) never remounts the label, and the click survives. The button also gets `aria-keyshortcuts` (glyphs map to `Enter`/`Backspace`) and a native `title` hint, "Press X for keyboard shortcut". Pass `hotkeyTooltip={null}` when a Radix tooltip already wraps the button; a caller `title` always wins. The badge sits outside the corner, so keep hotkey buttons clear of clip edges, like focus rings.

> **Do not reintroduce 3D bevels.** Never add `border-b-4` /
> `active:translate-y-*` to a button (inline or via a new constant). Buttons
> must read consistently flat across a footer — no mix of bevelled and flat.

### Button Policy

**All new buttons should use `PrimaryButton` or `SecondaryButton`** unless there is a specific reason not to (e.g., icon-only buttons, dropdown triggers, shadcn component internals).

- **PrimaryButton**: Guides the user toward the most important action on screen — the button they're most likely to click. There should typically be one primary action per view/section.
- **SecondaryButton**: Everything else — supporting actions, cancel/back, contextual options.

Do **not** use `<Button>` directly for user-facing actions. Reserve `<Button>` for structural/internal uses only (dropdown triggers, combobox triggers, shadcn wrappers).

### Button Selection Guide

| Context | Component | Visual |
|---------|-----------|--------|
| Main CTA / most-clicked action | `<PrimaryButton>` | Brand gradient, flat |
| Form submission | `<SubmitButton>` | Brand gradient, flat |
| Dialog confirmation | `<ConfirmButton variant="success">` | Brand gradient, flat |
| Destructive dialog action | `<ConfirmButton variant="destructive">` | Red, flat |
| Warning dialog action | `<ConfirmButton variant="warning">` | Orange, flat |
| Supporting/contextual action | `<SecondaryButton>` | Violet gradient + ring |
| Cancel/back/dismiss | `<SecondaryButton>` or `<CancelButton>` | Translucent slate |
| Colored contextual action | `<SecondaryButton color="sky">` | Colored background, flat |
| Navigation action | `<NavButton>` | Sky blue, flat |
| Edit action | `<EditButton>` / `<EditIconButton>` | Toxic violet→emerald cyberpunk blend, flat |
| Destructive page action | `<DestructiveButton>` | Red, flat |

> `PrimaryButton`, `SubmitButton`, and `ConfirmButton variant="success"` share the brand gradient visual. Choose based on HTML semantics and context, not appearance.

### Button Sizing

Button dimensions come from the base `<Button>` `size` prop only. Brand
wrappers pass `touch`, which adds a 44px target below `sm` and keeps the same
desktop height for every brand button. Do not put height, min-height, max-height,
`size-*` or vertical padding in a button `className` or `style`;
`draftforge/no-button-size-override` blocks it.

| Size | Desktop | Use |
|---|---|---|
| `xs` / `sm` / `default` / `lg` | 24 / 32 / 36 / 40px | Text buttons |
| `content-sm` / `content` | grows from 32 / 36px | Wrapped labels and stacked button content |
| `icon-2xs` / `icon-xs` / `icon-sm` / `icon` | 20 / 24 / 32 / 36px | Icon buttons; brand `icon-sm`/`icon` grow to 44px below `sm` |

Pass `touch` to a structural `<Button>` that needs the touch target, and
`touch={false}` to a brand wrapper only inside a dense control that already has
a larger hit area. Geometry-owned controls (calendar cells, floating action
buttons) need a line-level disable with a reason.

---

## Border Colors

| Class | Usage |
|-------|-------|
| `border-border` | Standard borders (slate-700) |
| `border-glow` | Glowing violet borders |
| `ring-ring` | Focus rings (violet-600) |

---

## Component Patterns

### Breadcrumbs

**ALWAYS use `<EntityBreadcrumb>` on detail pages** (organization, league, event, series, tournament). Never build manual breadcrumb nav elements.

```tsx
import { EntityBreadcrumb, type BreadcrumbSegment } from '~/components/ui/entity-breadcrumb';

// Entity types: 'organization' | 'league' | 'event-series' | 'event' | 'tournament'
// Each segment shows a small type label above the name

<EntityBreadcrumb segments={[
  { type: 'organization', label: 'DTX', href: '/organizations/1' },
  { type: 'league', label: 'DTX League', href: '/leagues/1' },
  { type: 'tournament', label: 'Weekly Inhouse #12' },
]} />
```

Renders as a hierarchical breadcrumb with type labels (e.g., "ORGANIZATION" above "DTX"). The last segment is non-clickable (current page). Uses the shadcn Breadcrumb primitives internally.

**Pages that must have breadcrumbs:**
- `/organizations/:id` — Organization
- `/leagues/:id` — Organization → League
- `/events/:id` — Organization → Event
- `/event-series/:id` — Organization → Event Series
- `/tournament/:pk` — Organization → League → Tournament
- `/rollcall/:eventId` — Organization → Event → Roll Call

### Cards with Depth

```tsx
<div className="bg-base-300 border border-border rounded-lg p-4">
  <h3 className="text-foreground">Card Title</h3>
  <p className="text-muted-foreground">Description</p>
</div>

// With hover glow
<div className="bg-base-300 border border-border rounded-lg p-4 glow-hover">
```

### Buttons

```tsx
// Primary CTA (brand gradient, flat soft-shadow lift)
<PrimaryButton>Create Tournament</PrimaryButton>
<PrimaryButton size="lg">Large CTA</PrimaryButton>

// Form submission
<SubmitButton loading={isSubmitting}>Save Changes</SubmitButton>

// Dialog confirmation
<ConfirmButton variant="success">Approve</ConfirmButton>
<ConfirmButton variant="destructive">Delete</ConfirmButton>

// Secondary (default brand violet gradient + ring)
<SecondaryButton>Settings</SecondaryButton>

// Secondary with colored background
<SecondaryButton color="cyan">Colored Action</SecondaryButton>

// Avoid using <Button> directly for user-facing actions.
// Reserve for structural uses: dropdown triggers, combobox triggers, etc.
```

### Brand Select

User-facing value pickers (draft order, roles, MMR bracket, sort key) use the brand-styled Select family from `~/components/ui/brand-select`, not the bare shadcn `<Select>` primitive. The brand version maps the trigger onto `bg-base-300` with a violet hairline, renders the popover content on the brand violet-glow surface, and highlights items with the `brandSecondary` gradient on focus / hover.

```tsx
import {
  BrandSelect,
  BrandSelectContent,
  BrandSelectItem,
  BrandSelectTrigger,
  SelectValue,
} from '~/components/ui/brand-select';

<BrandSelect value={order} onValueChange={setOrder}>
  <BrandSelectTrigger size="sm" className="w-9 justify-center">
    <SelectValue placeholder="—" />
  </BrandSelectTrigger>
  <BrandSelectContent>
    {options.map((o) => (
      <BrandSelectItem key={o.value} value={o.value}>{o.label}</BrandSelectItem>
    ))}
  </BrandSelectContent>
</BrandSelect>
```

Sizes: `size="default"` (h-9, matches `PrimaryButton`), `size="sm"` (h-8, for tight columns like the UserStrip actionSlot). `SelectValue`, `SelectGroup`, `SelectLabel`, `SelectSeparator`, `SelectScrollUpButton`, `SelectScrollDownButton` are re-exported unchanged.

When to use the bare shadcn primitive: only when the surrounding surface already paints its own treatment that the brand select would clash with (rare — and document the exception inline next to the call site).

### Radio Buttons

Single-choice options use the shared `RadioGroup` / `RadioGroupItem` from `~/components/ui/radio-group`. The item carries the brand treatment, so call sites pass layout classes only:

| State | Treatment |
|-------|-----------|
| Unchecked | `border-primary/60` ring on a faint `bg-input/30` fill |
| Hover | Full `border-primary`, a faint `bg-primary/10` fill and a soft `--glow-violet` halo |
| Checked | `border-primary`, `bg-primary/15` tint, a `from-primary to-interactive` gradient dot and a `--glow-violet` glow |
| Focus (keyboard) | `ring-2 ring-ring` with a `ring-offset-background` gap, matching `<Switch>` |
| Disabled | `opacity-50`, no glow, `cursor-not-allowed` |

```tsx
import { RadioGroup, RadioGroupItem } from '~/components/ui/radio-group';
import { Label } from '~/components/ui/label';

<RadioGroup value={scope} onValueChange={setScope} className="flex flex-col gap-2">
  <div className="flex items-center gap-2">
    <RadioGroupItem value="future" id="scope-future" />
    <Label htmlFor="scope-future">Future entries only</Label>
  </div>
</RadioGroup>
```

The item stays 16px; the `<Label>` is the touch target. It sets its own padding, border and focus ring, so don't re-add `p-0` or colour overrides per call site. For a prominent choice where each option needs a title and description, use option cards that hide the item with `sr-only` and show a check icon, as `RankStatusRadioGroup` does.

### Links & Tabs

```tsx
// Standard link
<a className="text-secondary hover:text-secondary-hover">Link</a>

// Using utility class
<a className="text-link">Auto-hover Link</a>
```

### Status Indicators

```tsx
// Win/Loss
<span className="text-success font-bold">WIN</span>
<span className="text-error font-bold">LOSS</span>

// Ranking badge
<span className="bg-warning text-warning-foreground px-2 py-1 rounded">
  1st
</span>

// Info callout
<div className="bg-info/10 border border-info text-info p-3 rounded">
  Draft starts in 5 minutes
</div>
```

### User Avatars

**ALWAYS use `<UserAvatar>` component** for displaying user avatars. Handles Discord CDN, fallback generation, online indicators, and multiple sizes.

```tsx
import { UserAvatar } from '~/components/user/UserAvatar';

// From a UserType object
<UserAvatar user={user} size="md" />

// From partial data — pass the avatar hash for the REAL avatar.
// Omitting `avatar` falls back to a generated ui-avatars.com image,
// which makes the same user look different across the app.
<UserAvatar user={{ nickname: "Player", username: "player1", avatar: "abc123hash", discordId: "123" }} size="sm" />

// With online indicator
<UserAvatar user={user} size="lg" showOnline online />

// Captain border
<UserAvatar user={captain} size="md" border="captain" />

// Direct URL
<UserAvatar src="https://cdn.discordapp.com/avatars/..." size="sm" />
```

**Sizes:** `tiny` (16px) | `xs` (20px) | `sm` (24px) | `md` (32px) | `lg` (40px) | `xl` (48px)

**Borders:** `none` | `primary` (violet ring) | `muted` (subtle) | `captain` (gold ring)

**DO NOT** use `<img>` with `AvatarUrl()` directly — use `<UserAvatar>` which wraps `AvatarUrl` with proper loading states, fallback initials, and memoization.

**Pass the full identity, not a partial object.** `AvatarUrl` only builds the Discord CDN URL when it has `discordId` **and** the `avatar` hash (or a full `avatarUrl`); otherwise it falls back to a generated `ui-avatars.com` image. A `<UserAvatar user={{ nickname }} />` therefore renders a *different* avatar than the same user shown elsewhere. When the data comes from a serializer, expose `nickname` / `username` / `avatar` on the payload so the component can render the canonical avatar. (Real regression: the Discord activity log showed generated avatars because the log serializer didn't expose the avatar hash.)

### Display Names

**ALWAYS render a user's name via `DisplayName()`** from `~/components/user/avatar` — never a raw `username` / `nickname` / `discord_username` string. It applies the canonical priority (`nickname` → `username`) with an optional length cap, so the same person reads the same everywhere.

```tsx
import { DisplayName } from '~/components/user/avatar';

<span>{DisplayName(user)}</span>        // nickname → username → '?'
<span>{DisplayName(user, 20)}</span>    // truncates with … past 20 chars
```

**DO NOT** render `{user.username}` / `{log.discord_username}` directly — it bypasses the nickname preference and drifts from the rest of the UI.

### Data Tables

**Lists of records render through `<DataTable>`** (`~/components/ui/data-table`, TanStack Table on the shadcn `Table` primitives). Each record type has one column factory (`makeOpsNoticeColumns`) and one reusable `<Domain>Table` (`OpsNoticeTable`); pages pick columns by id instead of re-declaring them.

- The table fits its container (`table-fixed`): secondary columns get fixed widths and hide on small screens (`hidden md:table-cell`), one main column takes the rest and wraps. Sideways scrolling (`scrollX`) is opt-in.
- Data hidden on phones is stacked under the main cell in `text-xs text-muted-foreground`.
- Severity/state/category cells are `Badge`s; row actions are brand buttons (`SecondaryButton size="sm"`); numbers are right-aligned `tabular-nums`.
- Filtering uses the built-in toolbar (`enableToolbar`, columns opt in with `meta.filterLabel` / `meta.columnLabel`), not a hand-built filter row above the table.

**DO NOT** build record lists from flex rows: on mobile the text column collapses to one character per line. Build guide: the `table` skill.

---

## Navbar Styling

The navbar uses `bg-base-100` for elevation:

```tsx
<nav className="bg-base-100 shadow-sm">
  {/* Subtitle text uses text-text-secondary for visibility */}
  <span className="text-text-secondary">Subtitle</span>
</nav>
```

---

## Quick Reference

### Most Used Classes

```tsx
// Backgrounds
bg-base-900           // Page background
bg-base-300           // Cards, containers
bg-base-100           // Navbar, elevated
bg-primary            // Primary buttons
bg-secondary          // Secondary elements

// Text
text-foreground       // Primary text
text-muted-foreground // Muted text
text-text-secondary   // Subtitles, secondary
text-primary          // Brand color text
text-interactive      // Cyan accent text

// Status
text-success          // Green
text-warning          // Amber/gold
text-error            // Red
text-info             // Sky blue

// Effects
gradient-button       // Button gradient
glow-hover            // Hover glow effect
text-glow-violet      // Glowing text
border-glow           // Neon border

// Brand tokens (import from ~/components/ui/buttons)
brandGradient          // Primary CTA gradient (violet-to-blue)
brandSecondary         // Violet gradient + ring for secondary actions
brandErrorBg           // Muted wine error container
brandErrorCard         // Dark red error card
brandSuccessBg         // Success dialog surface gradient
brandSecondaryOpaque   // Opaque violet for colored backgrounds
brandBg                // Subtle brand surface gradient
brandGlow              // Brand glow shadow
```

### Color Values (oklch)

| Name | oklch | Approx Hex |
|------|-------|------------|
| violet-600 (primary) | `oklch(0.541 0.251 293)` | #7c3aed |
| indigo-500 (secondary) | `oklch(0.585 0.233 277)` | #6366f1 |
| cyan-400 (interactive) | `oklch(0.789 0.154 212)` | #22d3ee |
| sky-400 (accent) | `oklch(0.746 0.16 233)` | #38bdf8 |
| slate-950 (bg) | `oklch(0.129 0.042 265)` | #020617 |
| emerald-400 (success) | `oklch(0.765 0.177 163)` | #34d399 |
| amber-400 (warning) | `oklch(0.82 0.164 84)` | #fbbf24 |
| rose-500 (error) | `oklch(0.645 0.246 16)` | #f43f5e |

---

## Migration Notes

### From DaisyUI

DaisyUI and its hand-written class layer are gone (#74). Map any old markup like this:

| DaisyUI class | Use instead |
|---------------|-------------|
| `btn btn-*` | `<PrimaryButton>` / `<SecondaryButton>` / `<ConfirmButton>` |
| `card`, `card-body`, `card-title` | `<Card>` family, or Tailwind padding and type utilities |
| `card-compact` (raised card) | `card-3d` plus padding and radius utilities |
| `badge badge-*` | `<Badge>` |
| `modal*` | `<Dialog>` or `<ConfirmDialog>` |
| `alert alert-*` | `<Alert>` from `~/components/ui/alert` |
| `input input-bordered` | `<Input>` (`aria-invalid` for errors) |
| `loading loading-spinner` | `<Spinner>` from `~/components/ui/spinner` |
| `skeleton` | `<Skeleton>` |
| `navbar*`, `avatar`, `collapse*` | Flex utilities, `<UserAvatar>`, `<Collapsible>` |

The `bg-base-*` and `text-base-content` names come from DaisyUI but are now the brand surface tokens; keep using them.

### shadcn/ui Components

All shadcn components automatically use the theme:
- `<Button>` uses `--primary`
- `<Card>` uses `--card`
- Focus rings use `--ring` (violet)

### Default Button Focus

`app.css` gives every `<button>` and `[role=button]` a keyboard focus outline: `2px solid var(--color-ring)`, drawn inside the box (`outline-offset: -2px`) so a scroll container or `overflow-hidden` card cannot cut it. A button with no padding or radius utilities gets none: give a raw `<button>` its own `px-*`/`py-*`/`rounded-*`. `outline-none` and `focus-visible:*` utilities replace the default. A positioned child that fills the button (an avatar with `relative`) paints over an inset outline; pad the button (`p-1`) so the outline sits around the child, as the navbar avatar menu does.

---

## References

The pages below are AI-targeted review references. They live under `docs/theming-guide/ai/` (intentionally not listed in `mkdocs.yml` `nav:`, so they don't appear in the sidebar) and are linked from here rather than inlined, so their relative links resolve on their own pages. The hub is [AI References](theming-guide/ai/index.md).

The companion `brand` skill (`.claude/skills/brand/SKILL.md`) loads these same files on demand when reviewing or writing UI in `frontend/app/`. Update content in the reference pages and the skill picks it up automatically.

- [Scope](theming-guide/ai/references/scope.md)
- [Component Substitutions](theming-guide/ai/references/component-substitutions.md)
- [Inline Styles & Hardcoded Values](theming-guide/ai/references/inline-styles.md)
- [Review Checklist](theming-guide/ai/references/review-checklist.md)
- [Grep Recipes](theming-guide/ai/references/grep-recipes.md)
- [Severity Rubric](theming-guide/ai/references/severity-rubric.md)
- [ScrollArea inside Dialog](theming-guide/ai/references/scrollbars-dialogs.md)

---

## Updating This Guide

To add, change, or remove a brand-review rule, run the `/brand-update` slash command (`.claude/commands/brand-update.md`). It walks the lockstep edit of this guide, the AI references under `docs/theming-guide/ai/references/`, and the `brand` skill, and verifies that backlinks and reference links stay intact. Hand-editing one side without the other is a known drift source.

## Backlinks

- Skill entry point: `.claude/skills/brand/SKILL.md`
- AI references hub: `docs/theming-guide/ai/index.md`
- Update command: `.claude/commands/brand-update.md`
- Token SSOT: `frontend/app/app.css`
- Brand style constants: `frontend/app/components/ui/buttons/styles.ts`
- Buttons folder convention: `frontend/app/components/ui/buttons/README.md`
- Sibling skills delegating here: `.claude/skills/aesthetic/SKILL.md`, `.claude/skills/ui-styling/SKILL.md`, `.claude/skills/frontend-development/SKILL.md`
