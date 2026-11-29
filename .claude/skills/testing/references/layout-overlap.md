# Layout audit

The `layout` Playwright project fails when content overlaps other content, paints outside
the container that should clip it, paints past the edge of the card it sits in, has its ring,
outline or hover/focus growth cut by a clip container, or widens the document past the
viewport. jsdom has no layout engine, so unit tests cannot see any of it.

Every layout spec goes through one entry point, `auditLayout`, which runs every rule at
every viewport and in every state the walk reaches.

## Files

| File | Role |
|------|------|
| `frontend/tests/playwright/fixtures/layout.ts` | `auditLayout`, `expectLayoutClean`, `attachLayoutAudit`; the lower-level `sweepLayout`/`sweepRings`, report formatting, quarantine |
| `frontend/tests/playwright/fixtures/layoutProbe.ts` | In-page collision, escape and spill detector with the scroll walk; serialised by `page.evaluate()` |
| `frontend/tests/playwright/fixtures/ringProbe.ts` | In-page ring-clip detector, plus spill for forced focus/hover |
| `frontend/tests/playwright/fixtures/paintGeometry.ts` | Shared in-page paint extent and visual-container logic, installed as `window.__layoutPaint` |
| `frontend/tests/playwright/fixtures/layoutWalk.ts` | In-page trigger discovery and pointer-style activation for the state walk |
| `frontend/tests/playwright/helpers/audit-routes.ts` | Route discovery from `app/routes.tsx`, param resolvers, skip list |
| `frontend/tests/playwright/e2e/layout/routes.spec.ts` | One test per discovered route, plus the resolver guard |
| `frontend/tests/playwright/e2e/layout/dialogs.spec.ts` | Dialogs the walk cannot open from a route's default state |
| `frontend/tests/playwright/e2e/layout/*-selftest.spec.ts` | Static fixtures proving each rule and the walk fire and stay quiet; `retries: 0` |
| `frontend/tests/playwright/layout-known-findings.json` | Quarantine of known findings |

## Running

```bash
just test::pw::cicd-layout                                    # what CI runs
just test::pw::run --project=layout --no-deps tests/playwright/e2e/layout/routes.spec.ts
just test::pw::run --project=layout --no-deps tests/playwright/e2e/layout/routes.spec.ts -g '/leagues/:leagueId'
```

The project starts at 375x667 and is not `isMobile`; `auditLayout` resizes the same
document to each viewport itself.

## Rules

- **collision**: two in-flow leaf/text elements in the same positioning frame overlap by
  at least 64px². Fixed and sticky subtrees, dialogs, popovers, selects and tooltips are
  excluded from a page sweep; they layer by design. A dialog root is measured inside.
- **escape**: part of an element (at least 2px thick and 256px²) lies outside its clip
  ancestor, and `elementFromPoint` in that strip lands on the element, its subtree, or
  a `pointer-events:none` ancestor that paints it. Geometry alone is never reported.
- **spill**: an element's painted rect (border box, plus hard-edged `box-shadow` rings and
  outlines it has in that state) extends at least 2px past the nearest **visual edge** on
  that side: an ancestor with a visible border on that side, or one that bounds every side
  with a background different from its parent's, a hard-edged ring or outline, or a
  background image. A footer with only `border-t` bounds what is above it; its left and
  right are judged by the card around it. Nothing has to clip for this to fire, which is
  what the escape and ring rules cannot see. Skipped: an edge on a box that clips (escape
  and ring own that), fixed elements, sides with no edge inside their fixed layer, dialogs, popovers,
  tooltips and select content in a page sweep, and anything under `data-overhang`. Clip
  hosts between the element and its container cut the painted rect first, so content
  scrolled out of a scroller paints nothing. An absolutely positioned `::before`/`::after`
  counts as the element's paint, as it does for the ring rule, except the
  `[data-hotkey]::before` keycap, which hangs off its control by design. Descendants of a spilling element that spill
  the same container are one defect. Spill does not depend on outer scroll position, so it
  is measured once per state, not per scroll step. With `:hover` or `:focus-visible` forced
  (as for the ring rule), only transform growth over the resting box counts: a button that
  scales past its card on hover is a spill, a focus ring drawn over the card's edge is not.
- **ring**: paint outside the border box (a hard-edged ring, an outline and its offset, an
  absolutely positioned `::before`/`::after`, or a transform that differs from the resting one) is cut by at least 0.75px by a clip
  ancestor, while the box itself is inside it. On a scrolling axis the clip edge is the
  scrolled content's edge. `<body>`/`<html>` never clip. Measured at `rest`, then `focus`
  (`:focus-visible` forced on every control) and `hover` (`:hover` forced on every element
  a `:hover` rule grows), both via CDP `CSS.forcePseudoState`: nothing is really focused,
  clicked or hovered. Forced `:hover` does not reach a `group-hover` ancestor. Repeated
  elements are sampled three per style signature.
- **overflow**: the document is wider than the viewport (`scrollWidth > innerWidth`).
- **derailed**: activating a walk trigger left the route (see below).

Fix a ring finding at the clip, not the control: `inset-ring` for a control's outline,
`scroll-gutter` on a scroll body, `<ScrollArea>` content padding in
`viewportProps.className`, or an inset focus ring on a full-bleed control in an
`overflow-hidden` card. Fix a spill by keeping the box inside its card (`min-w-0`,
`box-border`, padding on the card instead of the child, an inset ring), or, when the
overhang is the design, mark it.

### `data-overhang`

A badge, notch or keycap that is meant to hang past its card's edge carries
`data-overhang` on itself or an ancestor:

```tsx
<span data-overhang className="absolute -top-2 -right-2 ...">3</span>
```

It opts the whole subtree out of the spill rule only; collision, escape and ring still
apply. Use it for intentional overhang, never to silence a box that grew too wide.

## Viewports and states

Defaults: `AUDIT_VIEWPORTS` = 375x667, 768x1024, 1440x900. At each viewport the audit
measures the **base** state, then walks:

| State | Trigger | Activation | Restored by |
|-------|---------|------------|-------------|
| `scroll:<container>@<fraction>` | each of the three deepest scroll containers | `scrollTop`/`scrollLeft` | the original offset |
| `tab:<id>` | each inactive `[role=tab]`, one tablist at a time | pointerdown, mousedown, pointerup, mouseup, click; then a trusted Enter | re-activating the original tab |
| `collapse:<id>` | closed `[aria-expanded=false]` disclosures (Radix Collapsible/Accordion) | the same | activating it again |
| `dialog:<id>` | `[aria-haspopup=dialog]` (dialogs, sheets, alert dialogs, popovers) | the same | Escape, verified closed |
| `menu:<id>` | `[aria-haspopup=menu]`, select triggers, comboboxes | the same | Escape, verified closed |

`<id>` is the trigger's `data-testid`, else its Radix value, `aria-label` or text, with
digits replaced by `#`. Triggers are re-found by that identity after every activation,
because React replaces controlled triggers. A dialog or menu state measures the overlay's
root (marked `data-layout-layer`) with every rule. Nothing inside an overlay is ever
clicked: no confirm, no submit.

States nest: a tab state walks the disclosures, dialogs and menus it revealed, and a dialog
state walks its own tabs and disclosures, named `tab:matches>dialog:edit`. Each trigger is
walked once per viewport, and a walk state reports only findings the base state did not
already report. Ring states inside a walk state are `<state>/rest|focus|hover`. Scroll
states inside a walk state are `<state>+scroll:...`. The route sweep leaves the navbar's own
triggers to the `/` route (`walkExclude`).

A trigger whose activation moves `location.pathname` outside the route pattern records a
`derailed` finding, reloads the route and stops walking that tablist. A path the pattern
still matches (league and event tabs write their tab into the URL) is not a derail.

The audit also fails, as **blind**, when a state was skipped over the time budget, was
still loading when measured (an on-screen skeleton, `aria-busy`, or loading image), measured
zero candidates, could not be activated, or would not close on Escape, and when any non-GET
`/api/` request was sent during the walk. An unmeasured state must not pass as a clean
one. Settling requires three identical geometry samples. `unprobeable` is reported, not
gated. Layout tests do not retry.

## Route discovery

`routes.spec.ts` builds its test list at collection from `frontend/app/routes.tsx`
(`discoverRoutePatterns`), one test per route, so CI shards stay balanced. Each param
resolves through `PARAM_RESOLVERS` in `helpers/audit-routes.ts`, keyed by the param
(`:eventId`) or, where a param means different records on different routes, by its
preceding segment (`user/:pk`, `tournament/:pk`). Optional params and splats resolve to
the default tab; the walk reaches the others. Records come from the test endpoints
(`resolveAuditSeed`). `ROUTE_SKIPS` lists the routes not audited, each with a reason.

The guard test `every route has a param resolver or a skip reason` fails when a new route
has a param with no resolver and no skip entry, or a skip entry names a route that is gone.
Adding a route therefore means adding a resolver or a reasoned skip.

Each route test has a time budget (`ROUTE_BUDGET_MS`); states past it are recorded as
skipped and fail the route, never silently dropped.

## Writing an area layout spec

Set up the state, then audit it:

```ts
test('league matches tab', async ({ page }, testInfo) => {
  await visitAndWaitForHydration(page, `/leagues/${pk}/matches`);
  await prepareLayoutProbe(page);
  await expect(page.locator('[data-winner]').first()).toBeVisible();

  const audit = await auditLayout(page, {
    label: 'league:matches',          // quarantine scope
    root: '[role=tabpanel][data-state=active]',
    states: ['scroll', 'collapse'],   // default: every state kind
  });
  await attachLayoutAudit(testInfo, audit);
  expectLayoutClean(audit);
});
```

- `label` is the quarantine `route`: the route pattern, or `<area>:<name>`.
- `root` must match exactly one element; the audit throws otherwise. Default `<body>`.
- `viewports` defaults to `AUDIT_VIEWPORTS`. Pass one viewport when the state only exists
  at that width, and open it fresh per viewport when the component swaps between
  breakpoints.
- `exclude` skips subtrees for every rule and the walk; `walkExclude` only for the walk.
- `routePattern` lets the walk move within a route (tabs in the URL).
- Wait for the data the state needs before calling; the audit settles layout, not data.

Do not call `sweepLayout` or `sweepRings` directly in a new spec.

## A red route

1. Read the failure message: viewport, state, kind, both labels, and the key.
2. The `layout-walk` and `layout-states` attachments show every state attempted, its
   outcome, whether it settled, and the blind-spot counters.
3. Fix the layout. If the fix belongs to another PR, quarantine it instead.

## Quarantine

Add a row to `layout-known-findings.json`:

```json
{
  "route": "/events/:eventId/:tab?",
  "viewport": "768x1024",
  "state": "tab:signups",
  "kind": "spill",
  "findingKey": "<elKey, or 'keyA keyB' for a collision>",
  "owner": "<github login>",
  "issue": "#123",
  "note": "why it is not fixed here",
  "added": "YYYY-MM-DD"
}
```

`kind` is `collision`, `escape`, `ring`, `spill`, `overflow` or `derailed`. A ring row's
`state` is `rest`, `focus` or `hover` (or `<walk state>/<ring state>`). `route` is the
audit's `label`, never a resolved path, so rows survive a reseed. Matching is exact on
route, viewport, state, kind and key. The key is text-free,
`tag|testid|firstClass|@anchor/sibling.path`, with the path starting at the nearest
ancestor that has a `data-testid` or hand-written `id`; `overflow` uses `document` and
`derailed` the trigger (`tab:<id>`). A quarantined finding that stops firing fails as stale
until its row is deleted. `"intermittent": true` is the only exemption.

## Changing the detector

Every rule has a self-test with a true positive, a correctly-clipped negative, a shape
guard and a membership guard (`detector-selftest`, `ring-selftest`, `spill-selftest`), and
the walk has its own (`walk-selftest`). Break the rule you change and confirm its self-test
goes red before trusting a green run.
