# ScrollArea inside Dialog — clipping contract

Long forms inside `<DialogContent>` MUST scroll via shadcn `<ScrollArea>`, not raw `overflow-y-auto`. The Radix Viewport gives a brand-styled thin scrollbar; the OS-default scrollbar inside an otherwise-themed dialog reads as visual drift.

See [`THEMING-GUIDE.md` §"Dialog Widths"](../../../THEMING-GUIDE.md#dialog-widths) for width conventions; this reference covers the **clipping contract** that makes the ScrollArea inside a Dialog actually work.

## The rule

When `<DialogContent>` contains a `<ScrollArea>` (or any flex child that's expected to scroll), `<DialogContent>` MUST carry `overflow-hidden`.

```tsx
// ✓ correct
<DialogContent className="flex max-h-[90vh] flex-col overflow-hidden sm:max-w-2xl">
  <DialogHeader>…</DialogHeader>
  <ScrollArea className="flex-1 min-h-0 -mx-6 px-6">
    <div className="flex flex-col gap-4 pb-4">{/* form body */}</div>
  </ScrollArea>
  <DialogFooter>…</DialogFooter>
</DialogContent>

// ✗ wrong — form grows past the dialog edge, ScrollArea never scrolls
<DialogContent className="flex max-h-[90vh] flex-col sm:max-w-2xl">
  <ScrollArea className="flex-1 min-h-0 -mx-6 px-6">…</ScrollArea>
</DialogContent>
```

Decision dialogs (`ConfirmDialog`, plain `AlertDialog` with two buttons) do NOT need this — their content fits and never overflows. The rule applies only to form-heavy modals with a `<ScrollArea>` child.

## Why

shadcn's default `DialogContent` has no `overflow-hidden`. Without it, the chain unravels:

1. The form (`flex-1`) inside the dialog grows past `max-h-[90vh]` because nothing is clipping it.
2. The `<ScrollArea>` Root with `flex-1 min-h-0` inherits the unconstrained height — it has no definite parent height to bound against.
3. The Radix `<Viewport>` inside uses `height: 100%` (`size-full`). With no definite parent height, that resolves to `auto` (= content height).
4. Radix sees `viewport.scrollHeight === viewport.clientHeight` (no internal overflow), keeps the Viewport's `overflow` at `hidden`, and never enables the scrollbar.
5. Content renders past the dialog's visual edge. Users see broken layout; Playwright reports *"Element is outside of the viewport"* on clicks below the fold.

The Radix Viewport IS the scrolling element (per [radix-ui/primitives scroll-area source](https://github.com/radix-ui/primitives/blob/main/packages/react/scroll-area/src/scroll-area.tsx)) — it sets `overflow: scroll` itself, conditional on detected overflow. Once `<DialogContent>` clips, all the height calculations resolve and Radix enables the scrollbar.

## The `-mx-6 px-6` cancel trick

`<DialogContent>` carries `p-6` (24px padding). A naive `<ScrollArea>` inside that padding renders its scrollbar 24px in from the dialog edge — visible whitespace on the right of the scrollbar that looks unfinished. Cancel the padding on the ScrollArea and re-add it inside the viewport:

```tsx
<ScrollArea
  className="flex-1 min-h-0 -mx-6"            {/* cancel on the root */}
  viewportProps={{ className: 'px-6' }}        {/* re-add inside the scroll viewport */}
>
  <div className="flex flex-col gap-4 pb-4">{/* content lives here */}</div>
</ScrollArea>
```

Not `className="-mx-6 px-6"`: `className` styles the ScrollArea root, so `px-6` there only shrinks the viewport, and content flush with the viewport's edge loses its focus rings to the viewport's clip. Root padding is right only when the viewport itself should sit inset (a focusable scroll region inside a bordered panel).

This sits the scrollbar flush against the dialog's inner edge without chopping content horizontally, and keeps the focus rings of controls at the content's edge inside the viewport.

## Edge clipping: borders, rings and shadows

A scroll container (`<ScrollArea>` viewport, `overflow-y-auto`, `overflow-hidden` on `<DialogContent>`) clips everything painted outside its children's boxes. Tailwind `ring-*` and `shadow-*` are box-shadows painted *outside* the element, so a control flush against the container's edge loses that side.

- **Control outlines use `inset-ring`, never `ring-1`.** `brandSecondary`, `BrandSelectTrigger` and `brandDialogPanel` draw their hairline with `inset-ring inset-ring-<color>`, which paints inside the box and can't be clipped. Outer `ring-*` is for transient states (focus, selected, open).
- **Scroll bodies holding controls use `scroll-gutter`** (`app.css`): `-m-1 p-1`, so outer focus rings fit inside the clip and the content doesn't move. On a `<ScrollArea>` split it: `-m-1` on the root, `p-1` in `viewportProps.className` (`InfoDialog` does this).
- **`FormDialog` already pads its viewport**, so its children need no gutter of their own. `size="screen"` uses `DIALOG_SCREEN_SCROLL_ROOT_CSS` + `DIALOG_SCREEN_SCROLL_VIEWPORT_CSS` (`modal.tsx`); override them with `scrollClassName` (root) and `scrollViewportClassName` (viewport), as `SettingsDialog` does beside its desktop nav. The root-padded `DIALOG_SCREEN_SCROLL_CSS` is deprecated.
- **A full-bleed control in an `overflow-hidden` card** (a disclosure header that fills a rounded card) uses an inset focus ring: `outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring`.
- **The `layout` Playwright project enforces this**: `sweepRings` reports any ring, outline or hover/focus growth a clip container cuts, on every audit route and in every dialog in `e2e/layout/dialogs.spec.ts`.

```tsx
// ✗ border lost on the side touching the scroller
<button className="ring-1 ring-primary/70">…</button>
// ✓
<button className="inset-ring inset-ring-primary/70">…</button>

<div className="scroll-gutter min-h-0 flex-1 overflow-y-auto">…</div>
```

## Severity & review

Form-heavy `<DialogContent>` with a `<ScrollArea>` (or any flex-scroll child) but no `overflow-hidden` is a `block` finding. Symptoms reviewers will see:

- Visual: content rendering past the dialog's visual edge (often only visible at certain viewport sizes).
- Playwright: `Element is outside of the viewport` errors when clicking fields below the fold.
- Bug history: PR #220 fixed exactly this on the `EventSignupModal`.

See [grep-recipes.md §Dialogs](grep-recipes.md#dialogs) for the `rg` recipe that flags this.
