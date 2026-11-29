# Layout overlap sweep

The `layout` Playwright project fails when content overlaps other content, paints
outside the container that should clip it, or has its ring, outline or hover/focus growth
cut by a clip container. jsdom has no layout engine, so unit tests cannot see any of it.

## Files

| File | Role |
|------|------|
| `frontend/tests/playwright/fixtures/layoutProbe.ts` | In-page detector, serialised by `page.evaluate()`; closes over nothing |
| `frontend/tests/playwright/fixtures/layout.ts` | `prepareLayoutProbe`, `sweepLayout`, report formatting, quarantine loading and matching |
| `frontend/tests/playwright/e2e/layout/routes.spec.ts` | Every audit route at 375x667 then 1440x900, with the scroll walk on |
| `frontend/tests/playwright/fixtures/ringProbe.ts` | In-page ring-clip detector; `sweepRings` in layout.ts drives it |
| `frontend/tests/playwright/e2e/layout/dialogs.spec.ts` | Opens each dialog and sheet (route sweeps skip them) and sweeps its rings |
| `frontend/tests/playwright/e2e/layout/detector-selftest.spec.ts` | Injected fixtures proving each rule fires and stays quiet; `retries: 0` |
| `frontend/tests/playwright/e2e/layout/ring-selftest.spec.ts` | The same for the ring rules, on static `setContent` fixtures |
| `frontend/tests/playwright/layout-known-findings.json` | Quarantine of known findings |
| `frontend/tests/playwright/helpers/audit-routes.ts` | Route list shared with the mobile overflow audit |

## Running

```bash
just test::pw::cicd-layout                                    # what CI runs
just test::pw::run --project=layout --no-deps tests/playwright/e2e/layout/routes.spec.ts
```

The project starts at 375x667 and is not `isMobile`, because the sweep widens the
same document to 1440x900.

## What it reports

- **collision**: two in-flow leaf/text elements in the same positioning frame overlap by
  at least 64px². Fixed and sticky subtrees, dialogs, popovers, selects and tooltips are
  excluded; they layer by design.
- **escape**: part of an element (at least 2px thick and 256px²) lies outside its clip
  ancestor, and `elementFromPoint` in that strip lands on the element, its subtree, or
  a `pointer-events:none` ancestor that paints it. Geometry alone is never reported.
- **ring**: paint outside the border box (a hard-edged `box-shadow` ring, an outline and
  its offset, or a transform that differs from the element's resting one) is cut by at
  least 0.75px by a clip ancestor, while the box itself is inside it. On a scrolling axis
  the clip edge is the scrolled content's edge, so a cut that scrolling reveals is not a
  finding and nothing is scrolled. `<body>`/`<html>` never clip; absolute and fixed
  elements are only clipped by hosts their containing block sits in. State `rest`, then
  `focus` (`:focus-visible` forced on every control) and `hover` (`:hover` forced on every
  element a `:hover` rule gives a ring, outline, shadow or transform), both via CDP
  `CSS.forcePseudoState`: nothing is really focused, clicked or hovered, so a Radix tab
  does not activate and no hover card fetches. Forced `:hover` does not reach a
  `group-hover` ancestor. Repeated elements are sampled three per style signature. Route
  sweeps exclude dialogs, popovers, selects and tooltips; `dialogs.spec.ts` covers dialogs
  and sheets, one test per dialog and listed viewport.

  Fix a ring finding at the clip, not the control: `inset-ring` for a control's outline,
  `scroll-gutter` on a scroll body, `<ScrollArea>` content padding in `viewportProps.className` (root padding shrinks the viewport),
  or an inset focus ring on a full-bleed control in an `overflow-hidden` card.

Each finding names a **state**: `base`, or `scroll:<container>@<fraction>`. A container
is named by its own `data-testid`/`id`, else by its nearest named ancestor plus its
`data-slot` (`~2`, `~3` break ties). Page content lives in the `#outlet_root` scroll
area, state `scroll:outlet_root>scroll-area-viewport@<fraction>`, so findings below the
first screen show up only there.

A finding must survive a 300ms re-measure. While a state is measured, timers of 250ms or
more are held and started afterwards, so polling cannot move boxes mid-measure and no
retry or debounced handler is lost.

The route test also fails when a state was skipped over the time budget or was still
loading (an on-screen skeleton, `aria-busy`, or image) when measured: an unmeasured state
must not pass as a clean one. `unprobeable` is reported, not gated. Route tests do not
retry.

## A red route

1. Read the failure message: viewport, state, both labels, and the escaped rect.
2. The `layout-states` and `layout-ledger` attachments show every state attempted,
   whether it settled, and the blind-spot counters (`unprobeable`, `unsettled`,
   `skipped`).
3. Fix the layout. If the fix belongs to another PR, quarantine it instead.

## Quarantine

Add a row to `layout-known-findings.json`:

```json
{
  "route": "/events/:eventId",
  "viewport": "1440x900",
  "state": "scroll:outlet_root>scroll-area-viewport@1",
  "kind": "escape",
  "findingKey": "<elKey, or 'keyA keyB' for a collision>",
  "owner": "<github login>",
  "issue": "#123",
  "note": "why it is not fixed here",
  "added": "YYYY-MM-DD"
}
```

`kind` is `collision`, `escape` or `ring`; a ring row's `state` is `rest`, `focus` or
`hover`. `route` is the route's `name` in `helpers/audit-routes.ts`, or `dialog:<name>`
for a `dialogs.spec.ts` case, never a resolved path, so rows survive a reseed. Matching is exact on route, viewport, state, kind and key. The key
is text-free, `tag|testid|firstClass|@anchor/sibling.path`, with the path starting at
the nearest ancestor that has a `data-testid` or hand-written `id`. A quarantined finding that stops firing fails the
route as stale until its row is deleted. `"intermittent": true` is the only exemption.

## Changing the detector

Every rule has a self-test with a true positive, a correctly-clipped negative, a shape
guard and a membership guard. Break the rule you change and confirm its self-test goes
red before trusting a green run.
