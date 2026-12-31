# Grep Recipes

Copy-paste `rg` recipes for finding brand violations across the [in-scope](scope.md) tree. Run from the draftforge repo root.

## Define the scope once

```bash
SCOPE=frontend/app
```

Most recipes glob `--glob '!**/components/ui/**'` to skip the bare shadcn primitives (those are out of scope for this skill).

## Buttons

```bash
rg -n '<button[^>]*onClick' "$SCOPE" --glob '!**/components/ui/buttons/**' --glob '!**/components/ui/button.tsx'
rg -nB1 -A2 '<Button[^>]*onClick' "$SCOPE" --glob '!**/components/ui/**' \
  | rg -B1 -A2 -v 'DropdownMenu|Popover|Command|Combobox'
rg -nB0 -A0 '<button[^>]*bg-primary|<Button[^>]*bg-primary' "$SCOPE"
rg -n '<Button[^>]*type=["\x27]submit' "$SCOPE" --glob '!**/components/ui/**'

# Reintroduced 3D bevel — buttons are flat. Any hit is a finding (incl. inside buttons/).
rg -n 'border-b-4|active:border-b-0|active:translate-y-' frontend/app -g '*.tsx' -g '*.ts'
```

## Avatars & Display Names

```bash
rg -n '<img[^>]*(src=\{[^}]*[Aa]vatar|src=\{[^}]*\.avatar|cdn\.discordapp)' "$SCOPE"
rg -n 'AvatarUrl\s*\(' "$SCOPE" --glob '!**/UserAvatar*'

# <UserAvatar> fed an inline partial object — manually check each for a missing `avatar` hash
rg -nP '<UserAvatar[^>]*user=\{\{(?![^}]*avatar)' "$SCOPE"

# Raw username/nickname rendered in JSX instead of DisplayName() — manual review per hit
rg -n '\{[a-zA-Z_.]*\.(username|nickname|discord_username)\}' "$SCOPE" --glob '!**/UserAvatar*' --glob '!**/avatar.tsx'
```

## Breadcrumbs

```bash
rg -nB0 -A2 '<nav[^>]*>' "$SCOPE/routes/(organizations|leagues|events|event-series|tournament|rollcall)/"
rg -n '<Breadcrumb\b' "$SCOPE/routes/(organizations|leagues|events|event-series|tournament|rollcall)/"
```

## Selects

```bash
# Bare shadcn Select primitive in a user-facing picker (should use BrandSelect family)
rg -n "from '~/components/ui/select'" "$SCOPE" \
  --glob '!**/components/ui/select.tsx' \
  --glob '!**/components/ui/brand-select.tsx'

# Hand-rolled color override on a SelectTrigger
rg -n '<SelectTrigger[^>]*className="[^"]*\b(bg-(slate|gray|zinc|neutral|stone)-|text-(black|white)\b)' "$SCOPE"
```

## Tokens and theme fit

`just frontend::lint-shadcn` catches most of these. Fixes: [themes.md](themes.md#pick-the-token-by-its-job).

```bash
rg -nP '(?<![\w-])(bg|text|border|ring|from|to)-(violet|indigo|slate|gray|zinc|sky|cyan|red|green)-\d' "$SCOPE" -g '*.ts*'
rg -nP '\[(#|rgba?\(|oklch\()' "$SCOPE" -g '*.ts*'
rg -nP '(?<![\w-])(text|fill|stroke)-(white|black)(?![\w-])' "$SCOPE" -g '*.ts*'
rg -nP '(?<![\w-])(from|via|to)-(primary|secondary|accent|selection|interactive|success|warning|error|info|destructive)\b' "$SCOPE" -g '*.ts*'
rg -nP '(?<![\w-])text-(accent|secondary)(?![\w-])' "$SCOPE" -g '*.ts*'
rg -n 'var\(--color-(primary|accent|border|ring|base)' "$SCOPE"
# Not linted: literal radius, font family
rg -n 'rounded-\[[0-9.]+(px|rem)\]|font-\[' "$SCOPE" -g '*.ts*'
```

## Inline styles

```bash
rg -n 'style=\{\{' "$SCOPE"
rg -n 'shadow-\[0[ _]0[ _]' "$SCOPE" --glob '!**/components/ui/buttons/**'
rg -n 'space-[xy]-' "$SCOPE"
rg -nP 'w-(\d+)\s+h-\1\b' "$SCOPE"
rg -n 'className=\{`[^`]*\$\{[^}]+\?' "$SCOPE"
```

## Dialogs

```bash
# DialogContent with bg-gradient override (will strip bg-background)
rg -nB0 -A2 'DialogContent[^>]*bg-gradient' "$SCOPE"
rg -nB0 -A2 'AlertDialogContent[^>]*bg-gradient' "$SCOPE"

# <Dialog> / <AlertDialog> missing Title (manual review per hit)
for primitive in DialogContent AlertDialogContent; do
  rg -nB0 -A20 "<$primitive" "$SCOPE" \
    | rg -B1 -A20 "<$primitive" \
    | rg -L "${primitive%Content}Title"
done

# Form-heavy DialogContent without a max-w override (too narrow for multi-field forms)
rg -nB0 -A2 '<DialogContent' "$SCOPE" | rg -L 'max-w-'

# Raw overflow-y-auto inside DialogContent — should be <ScrollArea>
rg -nB0 -A8 '<DialogContent' "$SCOPE" | rg -B1 -A2 'overflow-y-auto'

# <ScrollArea> child but no overflow-hidden — Radix Viewport never enables scrollbar
rg -nB0 -A12 '<DialogContent' "$SCOPE" \
  | rg -B12 'ScrollArea' \
  | rg -L 'overflow-hidden'
```

### Confirmation dialogs — anti-patterns

Every match below is a `block` finding.

```bash
# <AlertDialog> outside the canonical wrapper
rg '<AlertDialog\b' frontend/app -g '*.tsx' -g '*.ts' --glob '!**/components/ui/dialogs/**'

# window.confirm() in any .tsx/.ts
rg 'window\.confirm\(' frontend/app -g '*.tsx' -g '*.ts'

# <AlertDialogAction> / <AlertDialogCancel> outside components/ui/
rg '<AlertDialogAction\b|<AlertDialogCancel\b' frontend/app -g '*.tsx' --glob '!**/components/ui/**'

# Hand-rolled name-match destructive input (should use <DeleteDialog>)
rg '=== \w+\.name' frontend/app -g '*.tsx' --glob '!**/components/ui/dialogs/**'
```

## Keyboard hints

```bash
rg -n '<kbd[\s>]' "$SCOPE" --glob '!**/components/ui/kbd.tsx'
rg -nB1 -A4 '<(Primary|Secondary|Destructive|Confirm|Cancel)Button\b' "$SCOPE" \
  --glob '!**/components/ui/buttons/**' | rg -B4 -A1 '<Kbd\b'
```

## Component placement

```bash
fd -e tsx -e ts . "$SCOPE" | rg -v '/components/ui/' \
  | xargs -I{} rg -l '"@radix-ui/' {} 2>/dev/null
fd -g 'Button*.tsx' "$SCOPE" --exclude '**/components/ui/buttons/**'
```

## Smoke check

```bash
rg -n '<button[^>]*onClick|bg-violet-|bg-slate-[0-9]|<img[^>]*[Aa]vatar|style=\{\{|window\.confirm\(' \
  frontend/app --glob '!**/components/ui/**'
```
