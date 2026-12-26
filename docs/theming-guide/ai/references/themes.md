# Themes and Tokens

A theme is one CSS file of custom properties. Components read tokens and never name a theme. The full token tables and the *why* are in [`THEMING-GUIDE.md` §"Token Contract"](../../../THEMING-GUIDE.md#token-contract); this page is the short form for review.

## Where things live

| Change | File |
|---|---|
| A value of one theme | `frontend/app/styles/themes/<id>.css` |
| A formula all themes share (glow, ring, focus halo) | `frontend/app/styles/theme-recipes.css` |
| A fixed-meaning color (Radiant, ban, carry) | `frontend/app/styles/domain.css` |
| Token → utility mapping, named utilities (`bg-brand-*`, `card-edge`) | `frontend/app/app.css` |
| Theme list and the default | `frontend/app/theme/registry.ts` |
| Required tokens and contrast pairs | `frontend/app/theme/contract.ts` |
| Which theme a page shows | `resolveTheme()` in `frontend/app/theme/resolve.ts` |
| The `/themes` page and its samples | `frontend/app/features/themes/` |
| What an organization's colors turn into | `buildOrgThemeVars()` in `frontend/app/theme/orgTheme.ts` |
| What an organization may choose | `backend/org/theme/schemas.py`, then `just py::gen-org-theme-api` |
| The Appearance editor | `frontend/app/features/org-theme/` |

`frontend/tailwind.config.js` is not a token source. Findings that point there are wrong.

## Pick the token by its job

| Drawing | Use | Not |
|---|---|---|
| Text on a page or card | `text-foreground`, `text-foreground-strong` | `text-white` |
| Accent or secondary text and icons | `text-accent-ink`, `text-secondary-ink` | `text-accent`, `text-secondary` |
| Colored button or badge surface | `bg-success-fill/45`, `bg-destructive-fill` | `bg-success/45`, `bg-destructive` |
| The label on it | `text-fill-foreground` | `text-white` |
| Label on the main gradient | `text-primary-fill-foreground` | `text-white` |
| Text on a photo, scrim or domain badge | `text-on-media` | `text-white` |
| Domain color as text | `text-ban-ink`, `text-discord-ink` where an `-ink` form exists | `text-ban` |
| Control background with states | `bg-brand-control hover:bg-brand-control-hover` | `from-selection/20 to-accent/15` |
| Surface image over a solid color | `[background-image:var(--brand-bg)]` | `bg-gradient-to-r ...` |
| Label shadow | `[text-shadow:var(--label-shadow-soft)]` | A literal `text-shadow` |
| Halo | `shadow-[0_0_8px_var(--glow-primary)]` | A literal color |
| Input border, focus ring | `border-field`, `ring-focus-halo` | `border-input`, `ring-ring/50` |
| Card, button and panel corners | `rounded-card`, `rounded-button`, `rounded-section` | `rounded-[1.25rem]` |
| Heading face | Nothing: `h1`-`h6` and title slots have it. Elsewhere `font-heading` | A font family |

`bg-success/10 text-success` is still right: a light tint under text of its own color is not a fill. In CSS and arbitrary values write `var(--primary)`, never `var(--color-primary)`.

## Which gate catches it

| Gate | Catches |
|---|---|
| `draftforge/no-fixed-ink` | White or black text and icons; literal or named text shadows |
| `draftforge/no-inline-theme-gradient` | `from-`, `via-` and `to-` with a theme color |
| `draftforge/no-surface-as-ink` | `text-accent`, `text-secondary`; `bg-destructive` under a label |
| `draftforge/no-arbitrary-color-literals` | Color literals inside `[...]` |
| `theme-contract.test.ts` | Missing or unknown tokens, neutrals that ignore a background tint, `var()` of nothing, hue-named tokens, `--color-*` aliases, the default theme named outside the registry |
| `theme-css.test.ts` | Color values in CSS outside the theme files, unlayered rules that shadow a utility, `hover:text-primary` without the link cue |
| `theme-contrast.test.ts` | `bg-x/N text-x` and `bg-x-fill/N text-fill-foreground` without a contrast pair |
| `theme-utilities.test.ts` | What the named utilities compile to |

Review has to catch the rest: literal radii, font families and elevation, a token chosen for its neon look instead of its job, and text that names a color ("the violet button").

## Reviewing a theme change

- [ ] The change is in the theme's file and the registry, with no component edit. A component that needs one had a hard-wired value: fix that separately.
- [ ] `textSurface` and `tintSurface` in the registry equal `--base-200` and `--base-300`, and `colors` equals the tokens of the same names.
- [ ] Tintable surfaces, and the borders, quiet fills and muted text in `NEUTRAL_TOKENS`, keep `var(--surface-chroma, …)` and `var(--surface-hue, …)`.
- [ ] Values that repeat a color refer to it with `var()` or `color-mix()`.
- [ ] A flat theme uses one-color gradients for `--brand-*` control backgrounds and `--brand-title-bg`, not `none`: they carry hover, open and checked states.
- [ ] "No shadow" is `0 0 #0000` inside a shadow list and `0 0 0 transparent` for `--icon-shadow*`, never `none`.
- [ ] Domain colors keep their hue and meaning; only contrast justifies a change.
- [ ] The font package is imported in the theme file, and `--body-font` and `--heading-font` are full stacks.
- [ ] It was looked at on `/themes`, and `just test::pw::spec themes` passes.
- [ ] Overlays use the `components/ui` wrappers, which follow `PortalContainerContext`; a bare Radix `Portal` takes the page's theme inside a specimen.
- [ ] The server never reads the `df-theme` cookie: cached HTML is shared by all viewers.
- [ ] A theme organizations may pick is in the backend's `ThemeId`; any other has `orgSelectable: false`. A removed or renamed value is in `RETIRED_VALUES`.
- [ ] Organization input stays structured: no CSS, URLs or variable names from the API. Fixed-meaning colors are not in `ORG_VARIABLES`.
- [ ] A new kind of page that belongs to an organization is in `frontend/app/theme/pageOrg.ts`.
- [ ] No light mode: `className="dark"` stays on `<html>`.

How to add, rename or remove a theme, or add a token: [`THEMING-GUIDE.md` §"Working With Themes"](../../../THEMING-GUIDE.md#working-with-themes). How organization themes work: [§"Organization themes"](../../../THEMING-GUIDE.md#organization-themes).

## Severity

A class or value the lint rules reject is a `block`. A missing theme token, or one read through its `--color-*` alias, is a `block`. A literal radius or font family is a `warn`.
