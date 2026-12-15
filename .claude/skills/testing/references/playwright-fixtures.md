# Playwright Fixtures

Source: `frontend/tests/playwright/fixtures/`

## Auth Fixture (`fixtures/auth.ts`)

### Environment

```typescript
import { API_URL, BASE_URL } from './base-url';
```

`fixtures/base-url.ts` exports `BASE_URL` (this worktree's slot URL, e.g.
`https://localhost` or `https://localhost:12443`) and `API_URL` (`${BASE_URL}/api`).
`fixtures/auth.ts` and `fixtures/constants.ts` re-export both. Never write
`https://localhost` or read `DOCKER_HOST` in specs, fixtures or configs; a vitest guard
(`tests/unit/playwright-literal-guard.test.ts`) fails on either. Cookies use
`url: BASE_URL`.

### Login Functions

All login functions call backend `/api/tests/*` endpoints (TEST=true only).
They accept a `BrowserContext` and return `Promise<LoginResponse>`.

| Function | Endpoint | User |
|----------|----------|------|
| `loginAdmin(context)` | POST `/api/tests/login-admin/` | kettleofketchup (pk=1001, superuser) |
| `loginStaff(context)` | POST `/api/tests/login-staff/` | hurk_ (pk=1002, staff) |
| `loginUser(context)` | POST `/api/tests/login-user/` | bucketoffish55 (pk=1003, regular) |
| `loginUserClaimer(context)` | POST `/api/tests/login-user-claimer/` | user_claimer (pk=1011) |
| `loginOrgAdmin(context)` | POST `/api/tests/login-org-admin/` | org_admin_tester (pk=1020, DTX admin) |
| `loginOrgStaff(context)` | POST `/api/tests/login-org-staff/` | org_staff_tester (pk=1021, DTX staff) |
| `loginLeagueAdmin(context)` | POST `/api/tests/login-league-admin/` | league_admin_tester (pk=1030) |
| `loginLeagueStaff(context)` | POST `/api/tests/login-league-staff/` | league_staff_tester (pk=1031) |
| `loginAsUser(context, userPk)` | POST `/api/tests/login-as/` | Any user by PK |
| `loginAsDiscordId(context, discordId)` | POST `/api/tests/login-as-discord/` | Any user by Discord ID |

Call these before navigating: the page fetches `current_user` once on load and does not refetch after a later login.

### Response Type

```typescript
interface LoginResponse {
  success: boolean;
  user: { pk: number; username: string; discordUsername?: string; discordId?: string; mmr?: number; };
}
```

### Helper Functions

| Function | Purpose |
|----------|---------|
| `setSessionCookies(context, cookieHeader)` | Parse Set-Cookie header, set on context |
| `waitForHydration(page)` | Wait for React hydration to complete |
| `visitAndWait(page, url)` | Navigate + wait for hydration |

### Extended Test Fixture

Auth.ts exports a `test` fixture extending the external-API stub base (below):
- Overrides `context` to inject `window.playwright = true` (disables react-scan in tests)
- Provides all login functions as fixtures
- Provides `waitForHydration` and `visitAndWait` as fixtures

Usage in specs:
```typescript
import { test, expect } from '../../fixtures';

test('example', async ({ context, loginAdmin, visitAndWait, page }) => {
  await loginAdmin(context);
  await visitAndWait(page, '/organizations/');
  await expect(page.getByText('DTX')).toBeVisible();
});
```

## External API Stubs (`fixtures/external-apis.ts`)

E2E never talks to third-party APIs. `external-apis.ts` exports a `test` that wraps the
worker's `browser.newContext`, so every context gets `stubExternalApis(context)`: the
default `context`/`page` fixtures and contexts a spec opens with `browser.newContext()`.
It fulfills `https://api.github.com/**` with `{ stargazers_count: STUB_GITHUB_STARS }`
(the navbar star badge, `data-testid="githubStarCount"`), so a GitHub rate-limit 403
can't log a console error into specs that assert on console output (#418).
`IMAGE_HOST_PATTERNS` also stubs third-party images, including Brandfetch logos.
`e2e/external-api-stubs.spec.ts` verifies Brandfetch images load with `x-e2e-stub: 1`
even when the browser context is offline.

- `auth.ts`, `herodraft.ts` and `role-contexts.ts` extend it; a spec that imports `test`
  straight from `@playwright/test` gets no stub, so import from `../fixtures` (or
  `fixtures/external-apis`) instead.
- Browsers a spec launches itself (`chromium.launch()`) bypass it; call
  `stubExternalApis(context)` on their contexts if they load the navbar.
- A spec can override the stub with its own `page.route(GITHUB_API_PATTERN, ...)`, since
  later routes win (see `e2e/external-api-stubs.spec.ts`).

## HeroDraft Fixture (`fixtures/herodraft.ts`)

For multi-browser hero draft E2E scenarios.

### Functions

| Function | Endpoint | Purpose |
|----------|----------|---------|
| `getHeroDraftByKey(context, key)` | GET `/api/tests/herodraft-by-key/${key}/` | Get draft info by lookup key |
| `resetHeroDraft(context, draftId)` | POST `/api/tests/herodraft/${draftId}/reset/` | Reset draft to initial state |
| `createTestHeroDraft(context)` | POST `/api/tests/herodraft/create/` | Create a new test draft |

### Extended Fixture

Provides `captainA` and `captainB` (separate `BrowserContext` + `Page` per captain), `heroDraft` info object, and draft utility functions.

## Events Fixture (`fixtures/events.ts`)

For events E2E tests on the dedicated Events Test Org.

### Functions

| Function | Endpoint | Purpose |
|----------|----------|---------|
| `getEventsTestData(context)` | GET `/api/organizations/` + `/api/events/` | Look up Events Test Org and E2E Signup Event by name |
| `resetEventsData(context)` | POST `/api/tests/events/reset/` | Reset events: delete signups, delete generated events, reset E2E Signup Event |
| `triggerEventGeneration(context)` | POST `/api/tests/events/generate/` | Run `generate_upcoming_events()` synchronously (bypasses Celery beat) |
| `loginEventAdmin(context)` | POST `/api/tests/login-as/` (pk=5000) | Login as Events Test Org admin |
| `loginEventPlayer(context)` | POST `/api/tests/login-as/` (pk=5001) | Login as event player |

### Constants

| Export | Value |
|--------|-------|
| `EVENTS_ORG_NAME` | `'Events Test Org'` |
| `EVENTS_EVENT_NAME` | `'E2E Signup Event'` |

### Types

```typescript
interface EventInfo {
  pk: number;      // Event PK
  orgPk: number;   // Organization PK
  name: string;
  state: string;
}
```

### Usage Pattern for Repeater Generation Tests

```typescript
// 1. Login + reset
await resetEventsData(context);
await loginEventAdmin(context);

// 2. Create repeater via API
await context.request.post(`${API_URL}/events/repeaters/`, {
  data: { organization: 7, name: 'Test', frequency: 'daily', ... },
});

// 3. Trigger generation synchronously
await triggerEventGeneration(context);

// 4. Verify events were created
const resp = await context.request.get(`${API_URL}/events/?organization=7`);
const events = await resp.json();
```

## dota_lobby Fixture (`fixtures/dota-lobby.ts`)

For the dota-lobby specs against the simulated dota_lobby (`just test::dota-lobby up`).

| Function | Endpoint | Purpose |
|----------|----------|---------|
| `getDotaLobbyTestData(context)` / `resetDotaLobbyData(context)` | GET `/api/tests/dota-lobby/data/` / POST `.../reset/` | Seeded PKs, names, teams, fixed password; reset returns the same |
| `loginDotaLobby(context, role)` | POST `/api/tests/login-dota-lobby/<role>/` | `staff`, `rostered`, `registered`, `unregistered`, `league-staff` |
| `hasSimulator(context)` / `simulatorStatus(context)` | GET `/api/tests/dota-lobby/simulator/` | Gate: `test.skip(!(await hasSimulator(context)), SIMULATOR_SKIP_REASON)`. Waits up to 60 s for a simulator that answers but is still starting; false at once when nothing answers; throws with `DOTA_LOBBY_SIMULATOR_REQUIRED=1` |
| `seedLobbyRow(context, gamePk)` | POST `/api/tests/dota-lobby/games/<pk>/lobby/seed/` | A `waiting` lobby row without dota_lobby, for specs that check DraftForge's side of a lobby where no simulator runs (never with one running) |
| `sim.get/post/patch/delete(context, path)` | `/api/tests/dota-lobby-sim/<path>` | The simulator's `/v1/sim/<path>` (players, seats, chat, start, end, fail, settings) |
| `getSimLobby(context, lobbyId)` | GET `.../dota-lobby-sim/lobbies/<id>` | Simulated lobby: password, members and seats, chat |
| `getLobbyRow` / `waitForLobbyRow(context, gamePk, ready?, {previousId})` | GET `/api/tests/dota-lobby/games/<pk>/lobby/` | The game's latest lobby row; waits until accepted and created (or `ready`) |
| `requestLobby(context, gamePk, body?)` | POST `/api/games/<pk>/lobby/` | Staff create (expects `202`) |
| `openBracket`, `bracketNode`, `openMatchModal`, `closeMatchModal`, `expectLobbyState` | UI | Bracket page, node by `data-game-pk`, Match Details dialog, `lobby-state-badge[data-lobby-state]` |

## Discord Activity Fixture (`fixtures/discord-activity.ts`)

For the activity specs. No production SDK mocking: a same-origin harness page iframes
`/activity?frame_id=…&instance_id=…&platform=desktop&guild_id=…&channel_id=…` and plays
the Discord client's side of the embedded-app-sdk postMessage protocol.

| Function | Purpose |
|----------|---------|
| `setupDiscordActivity(context)` | POST `/api/tests/discord-activity/setup/`; returns instance, channel, fake OAuth code, user and draft ids |
| `openActivityHarness(page, setup)` | `page.route`s `${BASE_URL}/__activity_harness` to the harness HTML, opens it, returns a `FrameLocator` for the Activity |
| `harnessCommands(page)` | Commands the SDK sent (`AUTHORIZE`, `AUTHENTICATE`, ...; `CAPTURE_LOG` dropped) |

The harness answers handshake with READY, AUTHORIZE with the setup `code`, AUTHENTICATE
with a schema-valid user, SUBSCRIBE/UNSUBSCRIBE with `{evt}` and acks the rest with `null`.
The setup user captains the draft the Activity opens on, so switching views shows the
leave dialog (`activity-leave-dialog` / `activity-leave-confirm`).

## Fixture Index (`fixtures/index.ts`)

Re-exports all fixtures and helpers:
- Auth utilities (all login functions, types)
- HeroDraft utilities
- Events utilities (`getEventsTestData`, `resetEventsData`, `triggerEventGeneration`, `loginEventAdmin`, `loginEventPlayer`)
- General helpers (`visitAndWaitForHydration`, `waitForLoadingToComplete`)
- User card helpers (`getUserCard`, `removeUser`)
- Tournament helpers (`TournamentPage` class, `navigateToTournament`)
- League helpers (`LeaguePage` class, `navigateToLeague`)

## Locator Policy: Always Use `data-testid`

**All Playwright tests and demos MUST use `data-testid` selectors for element interaction.**

```typescript
// CORRECT — stable, decoupled from UI text
await page.locator('[data-testid="event-name-input"]').fill('Weekly Inhouse');
await page.locator('[data-testid="event-league-select"]').click();
await page.locator('[data-testid="event-league-option-7"]').click();

// WRONG — fragile, breaks when text or structure changes
await page.getByLabel('Event Name').fill('Weekly Inhouse');
await page.getByRole('combobox', { name: 'League' }).click();
await page.getByText('Events Test League').click();
```

**Exceptions (keep semantic locators):**
- `getByRole('option', { name: '...' })` — Radix `SelectItem` does NOT forward `data-testid` to the DOM, so use `getByRole('option')` for dropdown items
- `getByRole('heading')` — for asserting dialog/page titles (semantic validation)
- `getByRole('alertdialog')` — for confirmation dialogs (semantic structure)
- `getByRole('button', { name: /.../ })` — inside dialogs only (confirm/cancel buttons)

**When adding new UI components:**
1. Add `data-testid` to every interactive element (inputs, selects, buttons, checkboxes, tabs)
2. Use naming convention: `{feature}-{element}-{qualifier}` (e.g., `event-league-select`, `event-frequency-option-weekly`)
3. For dynamic list items: `{feature}-{element}-{id}` (e.g., `event-league-option-7`, `event-day-option-3`)

### Per-row testids for mutable lists

**Every row in a list that the test may mutate MUST carry a unique
`{feature}-{entity}-${id}` testid, and every action button inside the
row gets its own `{action}-{entity}-${id}` testid.**

Without this, specs end up doing `page.locator('[data-testid^="X-"]').first()`
and racing on whichever row is at index 0. Two specs running in parallel
on the same fixture mutate the same record. One verifies its own write
and sees the other spec's value → "element not found" flake.

Example (`frontend/app/routes/event.tsx` — signup admin actions):

```tsx
{signups.map((signup) => (
  <UserEventStrip
    data-testid={`event-signup-row-${signup.id}`}     // per-row container
    actionSlot={
      <>
        <SecondaryButton
          data-testid={`approve-signup-${signup.id}`}  // per-row action
          onClick={() => setApprovalSignup(signup)}
        >Approve</SecondaryButton>
        <DestructiveButton
          data-testid={`waitlist-signup-${signup.id}`} // per-row action
          onClick={() => signupActions.demote.mutate(signup.id)}
        >Waitlist</DestructiveButton>
      </>
    }
  />
))}
```

Spec consumes it by capturing the id from the API setup response, not
by selecting on order:

```typescript
const rsvpResp = await postWithCsrf(context, `${API_URL}/events/${event.id}/signup/`, {
  intent: 'rsvp',
});
const signup = await rsvpResp.json();          // ← capture id from setup

await page.getByTestId(`event-tab-signups`).click();
await expect(page.getByTestId(`event-signup-row-${signup.id}`)).toBeVisible();
await page.getByTestId(`approve-signup-${signup.id}`).click();   // never .first()
```

### Anti-pattern: `.first()` / `.nth()` on mutable selectors

`.first()` on a card/row/button locator is a code smell anywhere the
selected element is going to be **mutated**. It also breaks silently
when feature isolation later adds more rows to the same fixture — the
test starts checking a different record without complaining.

```typescript
// WRONG — races with every other spec editing the same org
const firstCard = page.locator('[data-testid^="usercard-"]').first();
await openEditModal(page, firstCard);
await fillEditField(page, 'nickname', 'TestNick');

// CORRECT — dedicated user, scoped assertion
const card = page.locator(`[data-testid="usercard-${TARGET_USERNAME}"]`);
await openEditModal(page, card);
await fillEditField(page, 'nickname', 'TestNick');
await expect(card.getByText('TestNick').first()).toBeVisible();
//                          ↑ first() OK here — scoped to one card
```

`.first()` is fine when it's truly the only element that could match
(a singleton dropzone label, a single navigation link, a tab) — visibility
assertions inside an already-scoped row, single-element-in-DOM filters.

### Audit grep — find rule violations quickly

```bash
# Specs that mutate AND pick a card/row by .first() or .nth() — race candidates
find frontend/tests/playwright/e2e -name "*.spec.ts" | while read f; do
  if grep -qE "saveEditModal|fillEditField|\"Save Changes\"|patchWithCsrf|postWithCsrf" "$f"; then
    grep -nE "\.(first|nth)\([0-9]*\)" "$f" | grep -ivE "// |page\.getByText"
  fi
done

# Interaction via text/role instead of data-testid
grep -rnE "getByText\([^)]+\)\.click\(\)|getByRole\(['\"](combobox|textbox|checkbox|radio)['\"]" \
  frontend/tests/playwright/e2e/
```

## CSRF Token Handling

DRF's `SessionAuthentication` enforces CSRF on POST/PATCH/DELETE requests. Use the CSRF helpers from event fixtures:

```typescript
import { postWithCsrf, patchWithCsrf } from '../../fixtures';

// Test endpoints (/api/tests/*) are @csrf_exempt — use context.request directly
await context.request.post(`${API_URL}/tests/events/reset/`);

// DRF ViewSet endpoints need CSRF
const resp = await postWithCsrf(context, `${API_URL}/events/repeaters/`, data);
```

## Writing New Fixtures

1. Create `fixtures/{feature}.ts`
2. Export login/helper functions
3. If extending the test fixture, use `test.extend<YourTypes>({...})`
4. Re-export from `fixtures/index.ts`
5. Import in specs from `../../fixtures`
