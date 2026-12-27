---
applyTo: "frontend/app/components/**,frontend/app/routes/**,frontend/app/features/**,frontend/app/theme/**,frontend/app/**/*.css"
---

# DraftForge brand & theming

Canonical: `.claude/skills/brand/SKILL.md` and `docs/THEMING-GUIDE.md` (single source of truth for the token contract, themes, button system, base scale, gradients and glow). A theme is one CSS file of tokens in `frontend/app/styles/themes/`; components read tokens and never name a theme. All themes are dark. The default is `neon`, violet and cyan.

## Component substitutions (block-level rule — flag with severity `block`)

- **Raw `<button>` is forbidden.** Use `PrimaryButton`, `SecondaryButton`, `ConfirmButton`, or `EditButton` from `frontend/app/components/ui/buttons/`. Pick based on intent, not color.
- **Raw `<img>` for a user avatar is forbidden.** Use `<UserAvatar>`.
- **Hand-rolled breadcrumb markup is forbidden.** Use `<EntityBreadcrumb>`.

## Styling rules

- **No inline `style={{}}` for colors / spacing / sizing.** Move to Tailwind classes or to the brand style constants in `frontend/app/components/ui/buttons/styles.ts` (`brandGradient`, `brandSecondary`, `brandBg`, `buttonLift`, etc.).
- **No palette classes or color literals** (`bg-slate-*`, `text-violet-*`, `bg-[#...]`). Use the `bg-base-*` scale and the tokens in `frontend/app/theme/contract.ts`.
- **No `text-white` / `text-black`.** By what is under the text: `text-foreground-strong` (page, card), `text-fill-foreground` (a `*-fill`), `text-primary-fill-foreground` (main gradient), `text-on-media` (photo, scrim, domain badge).
- **No surface color as text or under a label.** `text-accent-ink` and `text-secondary-ink`, not `text-accent` and `text-secondary`; `bg-destructive-fill` under a label, not `bg-destructive`.
- **No gradient from theme colors** (`from-primary to-accent`). Use `bg-brand-*` or `[background-image:var(--brand-*-bg)]`.
- **No `space-x-*` / `space-y-*`.** Use `flex` + `gap-*` (or `flex flex-col gap-*`).
- **No `w-N h-N` when width and height are equal.** Use `size-N`.
- **Use `cn(...)` for conditional classes.** Don't write manual ternary template literals.

## Where to look for the canonical rule

- Token names: `frontend/app/theme/contract.ts`. Values: `frontend/app/styles/`. Utilities: `frontend/app/app.css`.
- Themes, and which token fits which job: `docs/theming-guide/ai/references/themes.md`.
- Button style constants: `frontend/app/components/ui/buttons/styles.ts`.
- Substitution table (every raw element → replacement component): `docs/theming-guide/ai/references/component-substitutions.md`.
- Severity rubric (`block` / `warn` / `nit`): `docs/theming-guide/ai/references/severity-rubric.md`.

When a brand violation is found, cite the canonical section and propose the named replacement (don't just say "use the brand button" — say *which* brand button).
