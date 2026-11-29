# Review Checklist

Walk this list against any diff that touches an [in-scope source tree](scope.md). Every violation cites `file:line` and a section of `THEMING-GUIDE.md` for the *why*.

## 1. Brand Button Wrappers

- [ ] No raw `<button>` with hand-rolled Tailwind. Use the matching brand wrapper. → [substitutions](component-substitutions.md)
- [ ] No raw `<Button>` (from `~/components/ui/button`) with an `onClick` for a domain action. Reserve raw `<Button>` for dropdown / popover / combobox triggers and shadcn internals.
- [ ] Form submission uses `<SubmitButton>`, not `<Button type="submit">`.
- [ ] Dialog confirmation uses `<ConfirmButton variant="...">`, not `<PrimaryButton>` / `<DestructiveButton>`.
- [ ] Page-level destructive action uses `<DestructiveButton>`, not `<ConfirmButton variant="destructive">`.
- [ ] Edit affordance uses `<EditButton>` / `<EditIconButton>`, not a custom violet button.
- [ ] Icon-only buttons live in `frontend/app/components/ui/buttons/icons/` (not invented inline).
- [ ] No 3D bevel on buttons: no `border-b-4` / `active:border-b-0` / `active:translate-y-*` (inline or in a new constant). Buttons are flat. → [Button Lift](../../../THEMING-GUIDE.md#button-lift-flat)
- [ ] Dialog-footer action buttons are the same height. Use full-size action buttons (`ConfirmButton` / `CancelButton` / `SubmitButton` / `DestructiveButton` / `WarningButton`, all `min-h-11`) — don't mix in a default-height `<Button>`. → [Footer Button Height](../../../THEMING-GUIDE.md#footer-button-height)
- [ ] A "Close"/"dismiss" footer button is neutral (`<CancelButton>` / `<SecondaryButton>`), not red — red reads as a second destructive action next to the real one.

## 2. Mandatory Components

- [ ] `<UserAvatar>` for every avatar render. No raw `<img>` with `AvatarUrl()`. → [substitutions](component-substitutions.md#avatars-display-names)
- [ ] `<UserAvatar>` receives the full identity (`nickname`/`username`/`avatar`/`discordId`), not a partial object missing the `avatar` hash — a partial object forces the generated `ui-avatars.com` fallback. Serialized data must expose `nickname`/`username`/`avatar`.
- [ ] User names render via `DisplayName()` from `~/components/user/avatar`, never a raw `username` / `nickname` / `discord_username` string.
- [ ] `<EntityBreadcrumb>` on every detail page that requires it (organization, league, event, event-series, tournament, rollcall). → [substitutions](component-substitutions.md#breadcrumbs)
- [ ] No hand-built breadcrumb `<nav>` markup on those pages.
- [ ] Single-choice options use the shared `<RadioGroup>` / `<RadioGroupItem>`, not `<input type="radio">` or a per-call-site restyle. → [substitutions](component-substitutions.md#radios)
- [ ] New record lists use a `<Domain>Table` on `<DataTable>`, not flex rows or a raw `<table>`. → [substitutions](component-substitutions.md#tables)

## 3. Tokens vs Literals

- [ ] No `bg-violet-*` / `bg-indigo-*` for buttons — use `<PrimaryButton>` / `<SecondaryButton>` / `brandGradient`. → [inline-styles](inline-styles.md)
- [ ] No `bg-slate-*` for surfaces — use `bg-base-*`.
- [ ] No `text-slate-100` / `text-gray-*` — use `text-foreground`, `text-text-secondary`, `text-muted-foreground`.
- [ ] Status colors use semantic tokens: `text-success` / `text-warning` / `text-error` / `text-info`.
- [ ] Fixed meanings (Radiant/Dire, pick/ban, turn, positions, roles, medals, presence) use their domain token, chosen by meaning. → [Domain Colors](../../../THEMING-GUIDE.md#domain-colors)
- [ ] No hand-rolled gradients matching the brand — import the constant from `~/components/ui/buttons/styles`.
- [ ] No hex / oklch literals in `className` (`bg-[#...]`, `text-[#...]`). Exception: `[background-image:var(--brand-bg)]` arbitrary property on dialog surfaces.

## 4. Inline Styles

- [ ] No `style={{}}` for static styling. Dynamic computed values only. → [inline-styles](inline-styles.md)
- [ ] No `space-x-*` / `space-y-*`. Use `flex gap-*`.
- [ ] `size-*` for equal width/height, not `w-N h-N`.
- [ ] Conditional classes use `cn()`, not template-literal ternaries.

## 5. Glow / Effects

- [ ] Glow effects pull from utility classes (`text-glow-violet`, `text-glow-cyan`, `border-glow`, `glow-hover`, `gradient-glow-*`) or from `brandGlow` / `shadow-brand-glow`. Not hand-rolled `shadow-[...]`.
- [ ] `gradient-button` / `gradient-button-glow` for button gradient variants.
- [ ] `gradient-bg-subtle` / `gradient-hero` for page surface gradients.

## 6. Dialog Surfaces

- [ ] `<Dialog>` / `<AlertDialog>` content does NOT add `bg-gradient-to-*` overrides — `brandBg` is automatic and tailwind-merge will strip `bg-background`. → [substitutions](component-substitutions.md#dialogs)
- [ ] Custom dialog overlays use the arbitrary property `[background-image:var(--brand-bg)]`, not `bg-gradient-*`.
- [ ] `<Dialog>` / `<AlertDialog>` always include `<DialogTitle>` / `<AlertDialogTitle>` (use `className="sr-only"` if visually hidden).
- [ ] Confirmation flows use canonical wrappers from `~/components/ui/dialogs`:
  - Yes/no confirm (positive OR negative) → `<ConfirmDialog>` with the appropriate `variant`.
  - Destructive with a typed-name gate (League, Organization, Event Series) → `<DeleteDialog>` with `entityKind` + `entityName`.
  Never hand-roll `<AlertDialog>` for these. Never `window.confirm()` in `.tsx`/`.ts`.
- [ ] Control outlines (button/select/panel hairlines) use `inset-ring`, not `ring-1`/`ring-px`; scroll bodies holding controls carry `scroll-gutter`. → [edge clipping](scrollbars-dialogs.md#edge-clipping-borders-rings-and-shadows)
- [ ] Keyboard hints use `<Kbd>` from `~/components/ui/kbd`, never raw `<kbd>`.
- [ ] Buttons exposing a page-level shortcut use the `hotkey` prop, never a hand-rolled `<Kbd>` child. The base `<Button>` renders the prop as a `::before` corner badge plus `aria-keyshortcuts` and a `title` hint; `hotkeyTooltip={null}` drops the hint where a tooltip already wraps the button.

## 7. Component Placement

- [ ] Generic, shape-agnostic buttons live at root of `buttons/`.
- [ ] Icon-only variants live in `buttons/icons/`.
- [ ] Domain-specific buttons (Steam, Dotabuff, Discord, etc.) live in `buttons/<domain>/`.
- [ ] Page-specific buttons used in only one feature are co-located in the feature folder, NOT in `buttons/`.
- [ ] No new files under `frontend/app/components/ui/buttons/` without a barrel update in `index.ts`.

## 8. Accessibility

- [ ] Every interactive `<div>` / `<span>` with `onClick` also has keyboard support — usually means it should be a button.
- [ ] Icon-only buttons have `aria-label`.
- [ ] Decorative icons inside text-bearing buttons have `aria-hidden`.
- [ ] Forms use shadcn `<Form>` + `<FormField>` (not raw `<input>` + manual labels).
- [ ] Error messages render in `text-error` / `text-destructive` AND with text content (not color-only).
