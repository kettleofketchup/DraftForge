# DraftForge Theming Guide

## Theme Overview

A theme is a set of CSS custom properties: palette, gradients and glow, radii, borders and
shadows, fonts, and button treatment. Components read tokens and never name a theme, so a
new theme is one CSS file plus one registry entry, with no component edits.

The site is dark only. Four themes ship:

| Theme | Look |
|-------|------|
| `neon` (default) | Violet and cyan glow on deep slate, a neon cyber esports look for a draft UI |
| `slate` | Near-black and flat, hairline borders, a near-white main button, Inter |
| `aegis` | Burnished copper on warm charcoal, square corners, condensed headings (Sofia Sans) |
| `tidal` | Deep teal, pale aqua and sand, large radii, soft shadows, Nunito |

| File | Holds |
|------|-------|
| `frontend/app/styles/themes/<id>.css` | One theme's values, on `[data-theme='<id>']` |
| `frontend/app/styles/theme-recipes.css` | Formulas every theme shares, on `[data-theme]`; a theme may override them |
| `frontend/app/styles/domain.css` | Colors with a fixed meaning (Radiant, ban, carry, ...) |
| `frontend/app/app.css` | The `@theme inline` mapping from tokens to utilities, base rules, named utilities, animations. No color values except neutral black and white |
| `frontend/app/theme/registry.ts` | `THEMES` and `DEFAULT_THEME_ID` |
| `frontend/app/theme/contract.ts` | `REQUIRED_TOKENS`, `RECIPE_TOKENS`, `TINTABLE_TOKENS`, `NEUTRAL_TOKENS` and `CONTRAST_PAIRS` |
| `frontend/app/theme/resolve.ts` | `resolveTheme()`, the one place that decides which theme a page shows |
| `frontend/app/theme/orgTheme.ts` | `buildOrgThemeVars()`: the variables an organization's choices become |
| `frontend/app/features/themes/` | The `/themes` page and `ThemeSpecimen` |
| `frontend/app/features/org-theme/` | The organization theme's API client and its editor |

The server renders `<html data-theme>` with the page's organization theme, or with
`DEFAULT_THEME_ID` where there is none. It never uses the viewer's choice, so cached and
prerendered HTML is the same for every viewer. See [How a viewer's theme is
applied](#how-a-viewers-theme-is-applied) and [Organization themes](#organization-themes). Tailwind v4 reads its theme from
CSS: `frontend/tailwind.config.js` holds no tokens and changing it does nothing.

---

## Token Contract

Every theme defines every token below. `frontend/tests/unit/theme-contract.test.ts` fails
on a missing token, an unknown one, or a `var()` that resolves to nothing. Tokens marked ¹
have a default in `theme-recipes.css`, so a theme file may leave them out.

Read a token through its utility (`bg-card`, `text-accent-ink`). In CSS and arbitrary
values use the token itself, `var(--primary)`, never the alias `var(--color-primary)`: the
alias resolves on `:root` and ignores a nested `data-theme`.

### Core

| Tokens | Use |
|--------|-----|
| `--background`, `--foreground` | The page and its body text |
| `--card`, `--card-foreground`, `--popover`, `--popover-foreground` | Cards; menus, popovers and select lists |
| `--muted`, `--muted-foreground` | Quiet fills; tertiary text |
| `--base-50`, `--base-100`, `--base-200`, `--base-300`, `--base-400`, `--base-500`, `--base-600`, `--base-700`, `--base-800`, `--base-900`, `--base-950`, `--base-content` | The [surface scale](#background-scale) and text on it |
| `--text-primary`, `--text-secondary`, `--text-muted` | Text scale: `text-text-primary`, `text-text-secondary`, `text-text-muted` |
| `--primary`, `--primary-foreground`, `--primary-hover` | Brand color for text, icons, lines and tints. The main button uses `--primary-fill` instead. No component reads `--primary-hover` today |
| `--secondary`, `--secondary-foreground`, `--secondary-hover` | Secondary surface (badge, plain button) |
| `--accent`, `--accent-foreground` | Accent surface (menu hover) |
| `--interactive`, `--interactive-foreground` | Color of live and interactive details |
| `--border`, `--border-glow`, `--input` | Hairlines, and the fill of plain inputs. No component reads `--border-glow` today |
| `--sidebar`, `--sidebar-foreground`, `--sidebar-primary`¹, `--sidebar-primary-foreground`, `--sidebar-accent`, `--sidebar-accent-foreground`, `--sidebar-border`, `--sidebar-ring`¹ | The shadcn sidebar |
| `--chart-1`¹, `--chart-2`, `--chart-3`, `--chart-4`, `--chart-5` | Chart series |

`--background`, `--card`, `--popover`, `--muted`, `--input`, `--sidebar` and `--base-50` to
`--base-950` are tintable. Write them with the hue and chroma as fallbacks, so one pair of
variables can tint them all while their lightness stays with the theme:

```css
--card: oklch(0.279 var(--surface-chroma, 0.041) var(--surface-hue, 260));
```

Write the quiet tokens around them the same way: `--border`, `--field-border`,
`--muted-foreground`, `--secondary`, `--accent`, `--sidebar-accent` and the rest of
`NEUTRAL_TOKENS`. Otherwise an organization's tint leaves borders and badges in the theme's own
hue. Exempt are a brand color (neon's cyan `--secondary`), white, and a colorless film such as
slate's `--border`.

### Ink

Text and icon colors whose surface twin would be hard to read as text.

| Tokens | Use |
|--------|-----|
| `--foreground-strong` | The strongest text on a page or card: `text-foreground-strong` |
| `--accent-ink` | Accent-colored text and icons: `text-accent-ink` |
| `--secondary-ink`, `--secondary-ink-hover` | Secondary-colored text, icons and links: `text-secondary-ink` |

### Status

| Tokens | Use |
|--------|-----|
| `--success`, `--success-foreground`, `--success-surface`, `--success-tint` | Text and tints; label on a solid `bg-success`; opaque dialog and toast fill; body text on that fill |
| `--warning`, `--warning-foreground`, `--warning-surface`, `--warning-tint` | The same for warnings |
| `--error`, `--error-foreground`, `--error-surface`, `--error-tint`, `--error-strong-bg` | The same for errors; `bg-error-strong-bg` is the stronger tint of error cards |
| `--info`, `--info-foreground` | Informational text and tints |
| `--destructive`, `--destructive-foreground`, `--destructive-hover` | Destructive text, lines and tints of at most 25%. Under a label use `--destructive-fill` |
| `--selection`, `--selection-foreground`, `--selection-surface` | Selected items |

### Main action

| Tokens | Use |
|--------|-----|
| `--primary-fill`, `--primary-fill-end` | The two ends of the main button's gradient; equal in a flat theme |
| `--primary-fill-foreground` | Its label and icons |
| `--primary-fill-muted` | Small caption on it, such as the one above the page menu on phones |
| `--primary-fill-border` | Its outline, or `transparent` |
| `--primary-fill-inset`, `--primary-fill-inset-hover` | Film over the main fill behind the page menu on phones, or `transparent` |
| `--primary-fill-hover`, `--primary-fill-hover-end` | The two ends while hovered |
| `--primary-fill-hover-filter` | A CSS filter while hovered, or `none`. It changes the label too, so prefer the hover fills |

### Colored fills and disabled controls

| Tokens | Use |
|--------|-----|
| `--success-fill`, `--warning-fill`, `--interactive-fill`, `--accent-fill`, `--accent-fill-hover`, `--selection-fill`, `--destructive-fill` | The surface of colored buttons and badges, at any opacity: `bg-success-fill/45` |
| `--fill-foreground` | The one label color on all of them: `text-fill-foreground` |
| `--disabled-bg`, `--disabled-foreground`, `--disabled-opacity` | Disabled buttons, through `buttonDisabled` |
| `--disabled-image` | `initial` keeps a disabled button's own gradient; `none` removes it |
| `--disabled-icon` | Icon of a disabled button that otherwise shows the main fill |

### Glow

| Tokens | Use |
|--------|-----|
| `--glow-primary`¹, `--glow-interactive`¹, `--glow-info`¹, `--glow-error`¹ | Halos. `transparent` in a theme without glow |
| `--elevated-ring` | The 1px ring of `shadow-elevated` (navbar, game and team cards) |

### Surface backgrounds

Images laid over a solid color. A flat theme sets them to `none`, and the blobs to
`transparent`.

| Tokens | Use |
|--------|-----|
| `--brand-bg` | Dialogs and branded surfaces ([`brandBg`](#brand-surface-background-brandbg)) |
| `--brand-gradient`, `--brand-gradient-hover` | The main button. Always a gradient from its two fill tokens, in a flat theme too |
| `--brand-success-bg`, `--brand-destructive-bg`, `--brand-warning-bg` | Confirm dialogs |
| `--brand-error-bg`, `--brand-error-bg-hover` | Error containers and the admin menu trigger |
| `--brand-hero-bg`, `--brand-cta-bg`, `--hero-blob-1`, `--hero-blob-2` | Home and About |

### Control backgrounds

Each has a named utility: `--brand-secondary-bg` is `bg-brand-secondary`, its hover form is
`hover:bg-brand-secondary-hover`. These show state, so they must stay images: a flat theme
uses a one-color gradient, never `none`, and each state must differ from the resting one by
at least 1.1:1.

| Tokens | Use |
|--------|-----|
| `--brand-secondary-bg`, `--brand-secondary-bg-hover` | `SecondaryButton` |
| `--brand-edit-bg`, `--brand-edit-bg-hover` | `EditButton` |
| `--brand-highlight-bg`, `--brand-highlight-bg-hover` | `HighlightButton` |
| `--brand-close-bg`, `--brand-close-bg-hover` | The close button of dialogs and sheets |
| `--brand-error-action-bg`, `--brand-error-action-bg-hover` | `DestructiveButton` |
| `--brand-control-bg`, `--brand-control-bg-hover`, `--brand-control-bg-open`, `--brand-control-bg-checked` | `BrandSelect` and its items |
| `--radio-indicator-bg` | The radio dot: `bg-radio-indicator` |
| `--brand-title-bg` | Headline text clipped to an image: `brand-title` |
| `--control-hover-base` | The color under a hovered gradient button. `transparent` unless the theme wants one |

### Edges, fields and focus

| Tokens | Use |
|--------|-----|
| `--secondary-edge` | Outline of `SecondaryButton`: `inset-ring-secondary-edge` |
| `--select-edge`, `--select-edge-hover`, `--select-edge-open` | Outline of `BrandSelectTrigger` |
| `--node-edge` | Outline of matches in a bracket, thinned at the call site |
| `--field-border`, `--field-border-quiet` | Borders of inputs and text areas: `border-field`, `border-field-quiet` |
| `--ring`¹, `--focus-halo`¹ | Focus outline, and its soft form `ring-focus-halo` |

### Label and icon shadows

| Tokens | Use |
|--------|-----|
| `--label-shadow`, `--label-shadow-tint`, `--label-shadow-soft` | Main button; colored `PrimaryButton`; tabs, `NavButton` and filters: `[text-shadow:var(--label-shadow-soft)]` |
| `--icon-shadow`, `--icon-shadow-soft` | Icons in the same places, through `drop-shadow-[var(--icon-shadow)]`. For no shadow write `0 0 0 transparent`; `none` is invalid there |

A theme with a dark main label must not keep dark shadows here; a test checks it.

### Shape

| Tokens | Use |
|--------|-----|
| `--radius` | Base for `rounded-sm`, `rounded-md` and `rounded-lg` |
| `--control-radius` | Bare `rounded` |
| `--button-radius` | `rounded-button` |
| `--panel-radius` | `rounded-xl`, so the `Card` primitive |
| `--card-radius` | `rounded-card`: raised `card-3d` cards |
| `--section-radius` | `rounded-section`: page panels that are square in neon |

### Depth

| Tokens | Use |
|--------|-----|
| `--elevation` | Multiplies every stock shadow (`shadow-xs` to `shadow-2xl`); `0` flattens them all |
| `--card-edge` | An inset line on cards and panels: `card-edge` |
| `--card-lip`, `--card-shadow`, `--card-shadow-hover`, `--card-shadow-active`, `--card-lift` | The bottom lip, shadows and hover offset of `card-3d` |
| `--button-highlight`, `--button-highlight-tint` | The top highlight of the main button; the form used when the button also casts the dark shadow |

`--card-edge`, `--card-shadow*` and `--button-highlight*` sit inside a list of shadows. For
no shadow write `0 0 #0000`: `none` inside a list drops the whole `box-shadow`.

### Type

| Tokens | Use |
|--------|-----|
| `--body-font`, `--heading-font` | Real font stacks (not `inherit`): `font-sans` and `font-heading` |
| `--heading-weight-medium`, `--heading-weight-semibold`, `--heading-weight-bold` | What `font-medium`, `font-semibold` and `font-bold` mean on a heading |
| `--heading-tracking`, `--heading-tracking-tight`¹, `--heading-size-adjust` | Letter spacing, the same for a heading with `tracking-tight`, and `font-size-adjust` for a face that looks small |
| `--button-weight` | Weight of button labels |
| `--link-cue` | `none`, or `underline` when `--primary` looks like body text |

`h1` to `h6` and the card, dialog, alert dialog and sheet titles take the heading face by
themselves. Do not set a font on them.

---

## Working With Themes

### Add a theme

1. Copy `frontend/app/styles/themes/slate.css` to `themes/<id>.css` and put the new id in the
   selector. Do not start from `neon.css`: it is exempt from several contrast checks, and a
   copy fails them.
2. Change the values. A font comes from its `@fontsource` package, imported at the top of
   the theme file. There is no import line to add for the theme file itself:
   `styles/themes.ts` loads every file in the folder.
3. Add an entry to `THEMES` in `frontend/app/theme/registry.ts`. `textSurface` and
   `tintSurface` repeat the theme's `--base-200` and `--base-300`, and `colors` repeats
   `--foreground`, `--success`, `--warning` and `--error`; a test compares them. Set
   `gradient: false` if every background is one flat color. `maxTintChroma` is only for a
   theme whose contrast cannot take the strongest background tint; a new theme leaves it out.
4. Run the theme tests from `frontend/`:

    ```bash
    npx vitest run tests/unit/theme-contract.test.ts tests/unit/theme-css.test.ts \
      tests/unit/theme-contrast.test.ts tests/unit/theme-utilities.test.ts
    npm run typecheck
    ```

5. Look at it on [`/themes`](#preview-a-theme), where the registry entry adds a tile.
6. Run `just test::pw::spec themes`: it checks shapes, fonts and controls in every theme, and
   the layout of five dense pages in every theme but neon. Add the theme's font files to
   `THEME_FONTS` in `themes-page.spec.ts`; TypeScript reports a missing entry.
7. Decide whether organizations may pick it. A test fails until the registry and the backend
   agree. Either set `orgSelectable: false` in the registry entry, or
   [offer it to organizations](#offer-a-theme-to-organizations).

### Preview a theme

`/themes` shows every registered theme on the same real components: buttons, badges, tabs,
cards, a player table, form fields, a dialog, the draft clock, a hero draft and a bracket.
**Use** applies a theme to the whole site in that browser; **Use site default** goes back.
**Compare** shows a theme without applying it. The account menu and the About page link there.

`ThemeSpecimen` draws one theme inside a page that has another. Dialogs, selects, popovers,
menus and tooltips mount on `<body>` by default and would take the page's theme, so the
specimen provides its own element through `PortalContainerContext`
(`~/components/ui/portal-container`). Use the wrappers in `components/ui`; a bare Radix
`Portal` ignores the context. Toasts always have the applied theme.

### How a viewer's theme is applied

| Step | Where |
|------|-------|
| The choice is stored in the `df-theme` cookie for a year. No cookie means the site default, including later changes of it | `theme/cookies.ts` |
| An inline script, first in `<head>`, reads the cookie and sets `data-theme` before the first paint | `theme/headScript.ts` |
| After hydration React sets the same value and follows later choices | `theme/useAppliedTheme.ts` |

The script and `resolveTheme()` share test cases, so they cannot disagree. An unknown cookie
value shows the default. Never read the cookie on the server: nginx caches the HTML for all
viewers. `frontend/scripts/theme-prod-check.sh` serves a production build behind nginx to
check that, with the test stack up:

```bash
frontend/scripts/theme-prod-check.sh frontend/scripts/theme-cache-check.sh / /about /tournaments
```

Text needs 4.5:1 on what is under it. Edges, icons and disabled labels need 3:1.
`CONTRAST_PAIRS` lists every combination in use, and `theme-contrast.test.ts` measures every
registered theme, also under every background tint an organization can set. Only neon may stay
below a minimum, on the pairs in `neon-contrast-floors.json`. The test also keeps `--primary`
apart from the status, side and draft colors, `--secondary` apart from the main button, and
`--base-200` at lightness 0.32 or less.

Values that repeat a color should refer to it, `var(--primary)` or
`color-mix(in oklab, var(--primary) 50%, transparent)`, so one edit carries, and so does an
organization's own color.

### Organization themes

An organization can pick one of the themes as a base and override a few values. Its admins do
that under **Appearance**, described in
[Organization Settings](features/organization-settings.md#appearance).

`resolveTheme()` picks the first that applies: the editor's preview, the theme of the page's
organization, the viewer's own choice, the site default. An organization's pages are its own
page and those of its leagues, events, event series, tournaments and hero drafts.

| Step | Where |
|------|-------|
| The backend validates and stores a base theme plus `primary`, `accent`, `background_tint`, `radius` and `heading_font`. No other names, no CSS | `backend/org/theme/` |
| Server-rendered pages carry the theme as `org_theme` and render its variables on `<html>` | `backend/org/theme/`, `root.tsx` |
| `pageOrg.ts` finds the page's organization, `ThemeController` loads its current theme | `frontend/app/theme/` |
| `buildOrgThemeVars()` derives every other value: readable text shades, button labels, hovers, outlines | `theme/orgTheme.ts` |

Colors with a fixed meaning (Radiant, ban, success, ...) are never set by an organization. The
derivation corrects a color that would be hard to read instead of refusing it, and
`orgThemeNotes()` says what it changed. A component needs no code for any of this as long as it
reads tokens.

Viewers can turn organization themes off for their browser with the switch on `/themes`. It
stores `df-org-themes=off`, which the head script also honors before the first paint. The
Discord Activity cannot see that cookie and has its own **Show organization theme** menu item.

nginx caches server-rendered HTML, so for up to 10 minutes after a change the first paint can
still show the old theme. The page requests the current one as soon as it loads.

#### Offer a theme to organizations

1. Add the id to `ThemeId` in `backend/org/theme/schemas.py`.
2. Add it to `RELEASED_VALUES` in `backend/org/tests/test_org_theme_schema.py`.
3. Run `just py::gen-org-theme-api` to regenerate `features/org-theme/api.generated.ts`. The
   editor lists the new theme from there.

`npx vitest run tests/unit/org-theme-registry.test.ts` compares the registry with the
generated list. A corner style or heading font works the same way with `Radius` and
`HeadingFont`; add its values to the table in `theme/orgTheme.ts`, where TypeScript reports a
missing entry.

#### Retire a value

Stored themes keep the names they were saved with, so a removed theme, corner style or font
needs a replacement. Do not remove it from `RELEASED_VALUES`.

1. Remove the value from its type in `schemas.py`.
2. Add it to `RETIRED_VALUES` there: `{"base": {"oldname": "slate"}}`. `base` needs a
   replacement; for another field `None` drops the override.
3. Regenerate the Zod file, then remove the theme or table entry from the frontend.

Stored rows are translated when they are read and rewritten the next time an admin saves. An
older page that still offers the value gets a `400`, which the editor shows on that field.

### Change the default

Set `DEFAULT_THEME_ID` in `frontend/app/theme/registry.ts`. Nothing else names a default.

Viewers who picked a theme keep it, also if they picked the old default. Everyone else gets the
new one. Tests that need a gradient or another trait of one theme set the `df-theme` cookie
(`setThemeCookies` in `tests/playwright/fixtures/theme.ts`).

### Rename or remove a theme

- **Rename:** change the file name, the selector and the registry `id` together. If it is the
  default, change `DEFAULT_THEME_ID` too; TypeScript reports it.
- **Remove:** delete the file and the registry entry. If it was the default, choose another.
- **Either way,** if organizations could pick it, [retire the old id](#retire-a-value).
- **Neon** is also the subject of `theme-parity.test.ts` and the neon checks in
  `theme-contrast.test.ts`, which hold it to recorded values, and it is the fallback for an
  unknown `data-theme`. Changing its look, renaming it or removing it means updating those
  tests and fixtures, and moving the `:where(:root)` selector.

### Add a token

Add it to `REQUIRED_TOKENS`, to every theme file and to the table above. Map it in
`@theme inline` if classes need it. If text sits on it or is drawn in it, add the
combinations to `CONTRAST_PAIRS`.

---

## Surface, Ink or Fill

The same hue needs different lightness as a background, as text and under a label. Choose
by the job:

| Job | Token | Class |
|-----|-------|-------|
| Background of an area, a menu hover, a tint | surface | `bg-card`, `bg-accent`, `bg-primary/10` |
| Text or an icon on such a surface | ink | `text-foreground`, `text-accent-ink`, `text-primary` |
| Background under a button or badge label | fill | `bg-destructive-fill`, `bg-success-fill/45` |
| The label on a fill | the fill's label color | `text-fill-foreground`, `text-primary-fill-foreground` |

White and black text do not fit every theme. Choose by what is under the text:

| Under the text | Class |
|----------------|-------|
| Page, card, dialog, toast | `text-foreground`, or `text-foreground-strong` for the strongest |
| The main gradient | `text-primary-fill-foreground` |
| A `*-fill` color, or an edit, close or error-action background | `text-fill-foreground` |
| A photo, a scrim, a position, role or live badge | `text-on-media` (always white) |
| A bright data color | `text-on-bright` (always black) |

Text that only turns `text-primary` on hover or when active also needs
`[text-decoration-line:var(--link-cue)]` in the same state. Where the primary color looks
like body text, the underline is the only cue.

---

## What Must Not Be Hard-Coded

Each of these ties a component to one theme. `just frontend::lint-shadcn` and the tests in
`frontend/tests/unit/` catch them.

| Do not write | Write instead | Caught by |
|--------------|---------------|-----------|
| `bg-violet-500`, `text-slate-300` | A token, chosen by meaning | `shadcn/no-raw-colors`, `draftforge/no-raw-color-strings` |
| `bg-[#7c3aed]`, `shadow-[0_0_8px_rgba(124,58,237,.5)]` | `var(--token)`, or `color-mix()` of one | `draftforge/no-arbitrary-color-literals` |
| `text-white`, `fill-black` | The table above | `draftforge/no-fixed-ink` |
| `[text-shadow:0_1px_2px_rgba(0,0,0,.5)]`, `text-shadow-sm` | `[text-shadow:var(--label-shadow-soft)]` and its siblings | `draftforge/no-fixed-ink` |
| `from-primary to-accent` | `bg-brand-*`, or `[background-image:var(--brand-*-bg)]` for a surface | `draftforge/no-inline-theme-gradient` |
| `text-accent`, `text-secondary` | `text-accent-ink`, `text-secondary-ink` | `draftforge/no-surface-as-ink` |
| `bg-destructive text-foreground` | `bg-destructive-fill text-fill-foreground` | `draftforge/no-surface-as-ink` |
| A color value in CSS outside `styles/themes/` and `styles/domain.css` | A token | `theme-css.test.ts` |
| `hsl(var(--x))`, `rgb(var(--x))` | `var(--x)`; tokens hold whole colors | `theme-css.test.ts` |
| An unlayered `.text-error { ... }` in CSS | The generated utility | `theme-css.test.ts` |
| `hover:text-primary` alone | Add the link cue | `theme-css.test.ts` |
| A new `bg-x/N text-x`, or a new `*-fill/N` under a label | An opacity in use, or a new contrast pair | `theme-contrast.test.ts` |
| A token named after a hue (`--glow-violet`) | A name for its job (`--glow-primary`) | `theme-contract.test.ts` |
| A theme id in a component or selector | A token | `theme-contract.test.ts` (the default's id) |
| `rounded-[1.25rem]`, a font family, a literal glow | `rounded-card`, `font-heading`, a glow token | Review |

Black and white stay allowed in scrims, borders and box shadows (`bg-black/40`,
`shadow-black/30`): they work on any dark theme. `scripts/affected_tests.py` runs the theme
tests for any change to a CSS file under `frontend/app/`.

---

## Color Palette

Neon's brand colors. The values live in `styles/themes/neon.css`; other themes change them.

| Token | Neon value | Look | Usage |
|-------|------------|------|-------|
| `--primary` | `oklch(0.702 0.183 293)` | Light violet | Links, icons, badges, lines, tints |
| `--primary-fill` to `--primary-fill-end` | `oklch(0.606 0.25 292.717)` to `oklch(0.623 0.214 259.815)` | Violet to blue | Main button |
| `--secondary`, `--secondary-ink` | `oklch(0.702 0.183 195)` | Teal | Secondary surfaces, and their ink |
| `--accent`, `--accent-ink` | `oklch(0.52 0.14 233)` | Deep sky blue | Accent surfaces, and their ink |
| `--interactive` | `oklch(0.789 0.154 212)` | Cyan | Interactive details |
| `--ring` | `var(--primary)` | Light violet | Focus outline |

Primary buttons use the gradient through `<PrimaryButton>`, not a flat `bg-primary`.

---

## Background Scale

| Class | Usage |
|-------|-------|
| `bg-base-950` | Deepest background |
| `bg-base-900` | Recessed fields and wells |
| `bg-base-800` | Section backgrounds |
| `bg-base-700` | Recessed panels |
| `bg-base-600` | Navbar, deep cards |
| `bg-base-500` | Cards, elevated surfaces |
| `bg-base-400` | Hover backgrounds |
| `bg-base-300` | Containers, raised cards |
| `bg-base-200` | Cards, dropdowns; the lightest surface with colored text on it |
| `bg-base-100` | Elevated elements, cancel buttons |
| `bg-base-50` | Brightest elevated surface |

The page itself is `bg-background`. Lower numbers are brighter (elevated), higher numbers darker (recessed), in every theme.

---

## Text Colors

| Class | Usage |
|-------|-------|
| `text-foreground` | Primary text |
| `text-foreground-strong` | Strongest text: scores, names on dark panels |
| `text-text-secondary` | Secondary text, subtitles |
| `text-muted-foreground` | Muted, tertiary text |
| `text-secondary-ink` | Secondary-colored links and icons |

---

## Status Colors (Intentional Accents)

Use accents **intentionally** - don't scatter random colors.

| Status | Neon color | Class | Usage |
|--------|------------|-------|-------|
| Success | emerald | `text-success`, `bg-success` | Match won, completed |
| Warning | amber | `text-warning`, `bg-warning` | Achievements, rankings |
| Error (text/badges) | rose | `text-error`, `bg-destructive-fill` | Inline errors, delete buttons |
| Error (surfaces) | `error`/`selection` tints | `brandErrorBg` | Error containers — muted wine gradient |
| Error (cards) | `error-strong-bg` | `brandErrorCard` | Error cards within containers |
| Info | sky blue | `text-info`, `bg-info` | Informational callouts |
| Selection | violet | `bg-selection` | Selected items |

```tsx
// Status examples
<span className="text-success">Match Won</span>
<span className="text-warning">1st Place</span>
<span className="text-error">Connection Lost</span>
<Badge className="bg-info text-info-foreground">New Feature</Badge>
```

> **Error surfaces** use the theme's `--brand-error-bg` and `--error-strong-bg` (`brandErrorBg`, `brandErrorCard`); in neon that is a deep wine tint. Where a surface must be opaque (dialogs, toasts), use `bg-error-surface` / `bg-warning-surface` / `bg-success-surface` (see Domain Colors).

---

## Domain Colors

Some colors carry a fixed meaning: Radiant is always the same green, a ban is always
the same red, carry always has the same badge. Each of those meanings has its own token
in `frontend/app/styles/domain.css`, so changing one is a one-line edit and every page
follows it. Every theme shares them. A theme may only lighten or darken one, keeping its
hue, where contrast on its surfaces demands it.

Pick a token by **meaning**, not by shade. `pick` and `radiant` share a value today but
are separate tokens, so either can change without touching the other. The
`shadcn/no-raw-colors` "nearest theme tokens" hint matches shade only. It may offer
`bg-live` for an error badge, which is the wrong meaning.

Accents are text, border, ring and icon colors. Where an `-ink` form exists, text and
icons use it and the plain token keeps borders, tints and badges. `-surface` tokens are dark
fills that go behind an accent. Use opacity modifiers for tints (`bg-radiant-surface/60`,
`border-ban/40`) rather than adding a token per shade.

| Group | Tokens | Use for | Replaces |
|-------|--------|---------|----------|
| Team sides | `radiant`, `radiant-surface`, `dire`, `dire-surface` | Radiant/Dire labels, team panels, stat rows, side borders | `green-*` / `red-*` keyed on `team === 'radiant'` or `is_radiant` |
| Game-neutral sides | `side-first`, `side-first-surface`, `side-second`, `side-second-surface` | Side labels and panels for games without Radiant/Dire (Deadlock hero draft) | Reusing `radiant`/`dire` for non-Dota sides |
| Draft actions | `pick`, `pick-surface`, `ban`, `ban-ink`, `ban-surface` | Hero pick/ban slots, toasts, history, grid tints; team-draft "picked" | `green-*` / `red-*` keyed on `isPick`, `isBan`, `currentAction` |
| Draft turn | `turn`, `turn-foreground` | Hero draft: the slot acting now | `yellow-400` active slot |
| Team draft current pick | `current-pick`, `current-pick-foreground` | Team draft: the pick, captain or "your turn" acting now (green, unlike hero draft's yellow) | `green-500`/`green-600`/`green-800`/`green-900` current pick |
| Draft styles | `draft-snake`, `draft-normal`, `draft-normal-ink`, `draft-shuffle`, `draft-shuffle-ink` | Draft style cards and labels | `green`/`orange`/`purple` `-100`/`-600`/`-800` chips |
| Positions | `pos-carry`, `pos-mid`, `pos-offlane`, `pos-soft-support`, `pos-hard-support`, each with `-surface` | Position badges, tooltips and the position SVG icons (`fill-pos-*`) | `rose`/`cyan`/`emerald`/`violet`/`indigo` `-200`/`-800`/`-900`, icon hex fills |
| Site roles | `role-owner`, `role-admin`, `role-admin-ink`, `role-staff`, `role-staff-ink` | Owner/Admin/Staff badges and icons | `yellow-500` crown, `red-600`/`700` admin, `blue-600`/`700` staff |
| Rank status | `rank-ranked`, `rank-unranked` | Dota rank-status badges (active/previous vs never ranked) | `amber-300` / `blue-300` outline badges |
| Dota rank medals | `tier-herald`, `tier-guardian`, `tier-crusader`, `tier-archon`, `tier-legend`, `tier-ancient`, `tier-divine`, `tier-immortal` | Medal badges: `bg-tier-x/15 text-tier-x border-tier-x/30` | `zinc`/`amber`/`lime`/`sky`/`violet`/`red`/`cyan`/`yellow` medal maps |
| Hero attributes | `attr-str`, `attr-agi`, `attr-int`, `attr-all` | Attribute headers and tints in the hero grid | `red`/`green`/`blue`/`yellow` `-900/40` |
| Bracket sections | `bracket-losers`, `bracket-grand-finals`, `bracket-swiss` | Section and header tints for non-winners brackets (surfaces) | `red`/`purple`/`blue` `-900`/`-950` tints |
| Bracket edges | `bracket-edge-win`, `bracket-edge-lose`, `bracket-edge-idle` | Lines between bracket matches | Literal edge strokes |
| Signup status | `signup-tentative` | The Maybe (tentative) badge; other statuses use `info`/`warning`/`primary`/`success`/`error` | `violet-300`/`-500` |
| Placings | `medal-gold`, `medal-silver`, `medal-bronze`, `medal-bronze-foreground` | 1st/2nd/3rd, trophies | `yellow-500`, `gray-400`, `amber-700` |
| Presence | `online`, `offline`, `live` | Online dots, draft connection state, live match badges | `green-500` / `gray-400`/`500` / `red-500` dots |
| Match stats | `stat-gold`, `stat-xp` | GPM and XPM numbers | `yellow-400`, `blue-400` |
| Captains | `captain` | Captain names and the captain avatar ring | `yellow-400`/`yellow-500` |
| Search match | `search-match` | Heroes or rows matching the current search | `green-400`/`green-600` highlight |
| Third-party | `discord`, `discord-ink` | Discord buttons and links | `indigo-*` on Discord actions |
| Labels on media | `on-media`, `on-bright` | Text on photos, scrims and badges; text on bright data colors | `text-white`, `text-black` |

```tsx
// Team panel header
<div className={cn(team === 'radiant' ? 'bg-radiant-surface/60' : 'bg-dire-surface/60')}>
  <span className={team === 'radiant' ? 'text-radiant' : 'text-dire'}>{label}</span>
</div>

// Ban slot
<div className="border-ban/40 bg-ban-surface/60 text-ban-ink">BAN</div>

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
| Brand gradients, selection, focus | `bg-brand-*`, `selection`, `ring`, `--glow-primary`, brand constants | `violet-*` / `blue-*` gradients |
| Two-series comparisons | `chart-1` ... `chart-5` | `blue-500` vs `orange-500` bars |

If a meaning fits neither table, add a domain token (raw value in
`styles/domain.css`, `--color-*` mapping in `@theme inline`, a row above) rather than a raw class.

---

## Gradients and Glow

Gradients and glow belong to the theme; a flat theme switches them off. Use the named
classes, never `from-*`/`to-*` with a theme color or a literal glow.

| Class | Effect |
|-------|--------|
| `[background-image:var(--brand-hero-bg)]`, `[background-image:var(--brand-cta-bg)]` | Hero and call-to-action sections |
| `brand-title` | Headline text painted with the title background |
| `shadow-brand-glow` | Dark lift shadow of brand surfaces and active tabs |
| `shadow-brand-lift` | Glow and top highlight of the main button |
| `shadow-error-glow` | Glow of the error-colored line that divides a bracket |
| `shadow-elevated`, `shadow-hover` | Raised surface with a thin ring; a stronger shadow and glow on hover |
| `shadow-[0_0_8px_var(--glow-primary)]` | A one-off halo, always from a `--glow-*` token |
| `card-3d` | Raised card with a lip that lifts on hover; pair with `rounded-card` |
| `card-edge` | The theme's edge line on a panel; adds to any `shadow-*` or `ring-*` |

---

## Brand Button System

### Style Constants

Brand style constants live in `~/components/ui/buttons/styles`; most are re-exported from `~/components/ui/buttons`. They read theme tokens, so they look different per theme:

| Constant | Reads | Usage |
|----------|-------|-------|
| `brandGradient` | `--brand-gradient`, `--primary-fill-foreground` and the hover fills | Primary CTA color |
| `brandGradientDisabled` | `base-200`, `muted-foreground`, `border` | Muted surface of a disabled primary button |
| `brandLabelOnGradient` | `--label-shadow`, `--icon-shadow` | Shadows of labels and icons on the main gradient |
| `brandSecondary`, `brandSecondaryLift` | `bg-brand-secondary`, `--secondary-edge` | Supporting actions |
| `brandToxic`, `brandToxicGlowLift` | `bg-brand-edit`, `--fill-foreground` | `EditButton` and `EditIconButton`: in neon a selection-to-success "toxic" blend |
| `brandErrorBg` | `bg-brand-error` | Error container surfaces |
| `brandErrorCard` | `--error-strong-bg` | Error cards |
| `brandErrorPrimary` | `bg-brand-error-action` | `DestructiveButton` |
| `brandSuccessBg`, `brandWarningBg`, `brandDestructiveBg` | `--brand-success-bg` and siblings | Confirm dialog tints, over an opaque `bg-background` |
| `brandNeutralOpaque`, `brandNeutralOpaqueLift` | `base-100`, `base-50` | Cancel buttons on colored dialogs |
| `brandBg` | `--brand-bg` | Subtle surface background (default on dialogs) |
| `brandGlow` | `shadow-brand-glow` | Brand shadow |
| `brandGlowLift` | `shadow-brand-lift` | Glow and top highlight of the main button |
| `buttonLift` | `shadow-lg shadow-black/30`, `--button-highlight-tint` | The soft lift shared by brand buttons, see [Button Lift](#button-lift-flat) |
| `buttonDisabled` | `bg-disabled`, `--disabled-foreground`, `--disabled-opacity` | Disabled look of brand buttons |

### Brand Surface Background (`brandBg`)

All `Dialog` and `AlertDialog` content areas automatically include the `brandBg` gradient overlay. In neon this is a subtle violet-to-accent gradient on top of the solid `bg-background` base color; a flat theme sets it to `none`.

**Why CSS variables?** `brandBg` uses `[background-image:var(--brand-bg)]` instead of Tailwind's `bg-gradient-to-*` utilities. This is critical because `tailwind-merge` treats `bg-gradient-to-*` and `bg-{color}` as the same CSS group — so a gradient would silently strip `bg-background` from the dialog, making it translucent. Using the arbitrary property `[background-image:...]` sets only `background-image` (the gradient overlay) without touching `background-color`, so both coexist.

The confirm-dialog tints (`brandSuccessBg`, `brandWarningBg`, `brandDestructiveBg`) use the same pattern.

**Buttons need the opposite.** A brand wrapper renders `<Button>`, which carries `bg-primary`, and that must go. Control backgrounds are therefore named utilities (`bg-brand-secondary`, `bg-brand-edit`, ...), which tailwind-merge treats as a background color and lets replace `bg-primary`. Never write `[background-image:var(--brand-secondary-bg)]` on a button.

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
(the theme's glow + inset highlight). The `depth` prop is retained for backwards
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
| Destructive dialog action | `<ConfirmButton variant="destructive">` | Destructive fill, flat |
| Warning dialog action | `<ConfirmButton variant="warning">` | Warning color, flat |
| Supporting/contextual action | `<SecondaryButton>` | Secondary background + outline |
| Cancel/back/dismiss | `<SecondaryButton>` or `<CancelButton>` | Neutral |
| Colored contextual action | `<SecondaryButton color="sky">` | Colored background, flat |
| Navigation action | `<NavButton>` | Brand gradient, flat |
| Edit action | `<EditButton>` / `<EditIconButton>` | Edit background (neon: violet to emerald), flat |
| Destructive page action | `<DestructiveButton>` | Error-action background, flat |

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
| `border-border` | Standard borders |
| `border-field`, `border-field-quiet` | Inputs and selects; text areas and calendars |
| `inset-ring-secondary-edge`, `inset-ring-select-edge` | Control outlines |
| `ring-ring`, `ring-focus-halo` | Focus rings, solid and soft |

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

// Raised: lip, stacked shadow, lift on hover
<div className="card-3d rounded-card bg-base-300 p-4">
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

// Secondary (brand secondary background + outline)
<SecondaryButton>Settings</SecondaryButton>

// Secondary with colored background
<SecondaryButton color="cyan">Colored Action</SecondaryButton>

// Avoid using <Button> directly for user-facing actions.
// Reserve for structural uses: dropdown triggers, combobox triggers, etc.
```

### Brand Select

User-facing value pickers (draft order, roles, MMR bracket, sort key) use the brand-styled Select family from `~/components/ui/brand-select`, not the bare shadcn `<Select>` primitive. The brand version draws the trigger with `bg-brand-control` and a `--select-edge` outline, renders the popover content on `brandBg` with the theme's glow, and highlights items with `bg-brand-control-hover` on focus and `bg-brand-control-checked` when selected.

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
| Hover | Full `border-primary`, a faint `bg-primary/10` fill and a soft `--glow-primary` halo |
| Checked | `border-primary`, `bg-primary/15` tint, a `bg-radio-indicator` dot and a `--glow-primary` glow |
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
<a className="text-secondary-ink hover:text-secondary-ink-hover">Link</a>

// Primary link, underlined only on hover: carries the theme's link cue
<a className="text-primary [text-decoration-line:var(--link-cue)] hover:underline">Link</a>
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

**Borders:** `none` | `primary` (brand ring) | `muted` (subtle) | `captain` (gold ring)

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

The navbar uses `bg-base-600` with an elevated shadow:

```tsx
<nav className="border-b border-border bg-base-600 shadow-elevated">
  {/* Subtitle text uses text-text-secondary for visibility */}
  <span className="text-text-secondary">Subtitle</span>
</nav>
```

---

## Quick Reference

### Most Used Classes

```tsx
// Backgrounds
bg-background         // Page background
bg-base-300           // Cards, containers
bg-base-200           // Cards, dropdowns
bg-primary/10         // Brand tint
bg-accent             // Menu hover

// Text
text-foreground        // Primary text
text-foreground-strong // Strongest text
text-muted-foreground  // Muted text
text-text-secondary    // Subtitles, secondary
text-primary           // Brand color text
text-secondary-ink     // Secondary-colored text
text-fill-foreground   // Label on a bg-*-fill

// Status
text-success          // Success
text-warning          // Warning, achievements
text-error            // Error
text-info             // Information

// Shape and depth
rounded-card          // Raised cards
rounded-section       // Page panels
card-3d, card-edge    // Raised card; edge line
shadow-elevated       // Raised surface with a ring

// Brand constants (import from ~/components/ui/buttons)
brandGradient          // Primary CTA
brandSecondary         // Secondary actions
brandErrorBg           // Error container
brandErrorCard         // Error card
brandSuccessBg         // Success dialog tint
brandBg                // Subtle brand surface
```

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
- Focus rings use `--ring`

### Default Button Focus

`app.css` gives every `<button>` and `[role=button]` a keyboard focus outline: `2px solid var(--ring)`, drawn inside the box (`outline-offset: -2px`) so a scroll container or `overflow-hidden` card cannot cut it. A button with no padding or radius utilities gets none: give a raw `<button>` its own `px-*`/`py-*`/`rounded-*`. `outline-none` and `focus-visible:*` utilities replace the default. A positioned child that fills the button (an avatar with `relative`) paints over an inset outline; pad the button (`p-1`) so the outline sits around the child, as the navbar avatar menu does.

---

## References

The pages below are AI-targeted review references. They live under `docs/theming-guide/ai/` (intentionally not listed in `mkdocs.yml` `nav:`, so they don't appear in the sidebar) and are linked from here rather than inlined, so their relative links resolve on their own pages. The hub is [AI References](theming-guide/ai/index.md).

The companion `brand` skill (`.claude/skills/brand/SKILL.md`) loads these same files on demand when reviewing or writing UI in `frontend/app/`. Update content in the reference pages and the skill picks it up automatically.

- [Scope](theming-guide/ai/references/scope.md)
- [Themes & Tokens](theming-guide/ai/references/themes.md)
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
- Token SSOT: `frontend/app/theme/contract.ts` (names), `frontend/app/styles/` (values), `frontend/app/app.css` (utilities)
- Brand style constants: `frontend/app/components/ui/buttons/styles.ts`
- Buttons folder convention: `frontend/app/components/ui/buttons/README.md`
- Sibling skills delegating here: `.claude/skills/aesthetic/SKILL.md`, `.claude/skills/ui-styling/SKILL.md`, `.claude/skills/frontend-development/SKILL.md`
