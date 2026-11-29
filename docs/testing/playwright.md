# Playwright E2E Testing

This document covers Playwright end-to-end testing for DraftForge.

## Overview

Playwright is the recommended E2E testing framework, offering:

- **Parallel execution** - Tests run concurrently for faster feedback
- **Multiple browser support** - Chromium, mobile viewports
- **Auto-waiting** - Built-in smart waits for elements
- **Trace viewer** - Debug failed tests with screenshots and DOM snapshots

## Quick Start

```bash
# Install Playwright browsers (first time only)
just test::pw::install

# Run all tests headless
just test::pw::headless

# Open Playwright UI for interactive debugging
just test::pw::ui
```

## Test Structure

```
frontend/tests/playwright/
├── e2e/                    # Test specs organized by feature
│   ├── navigation.spec.ts
│   ├── tournaments/     # Tournament list: page, form, card layout, discovery (tabs, tiers, search)
│   ├── tournament/      # Single tournament tests
│   ├── match-stats/     # Match statistics tests
│   ├── 06-mobile/          # Mobile responsive tests
│   ├── draft/           # Captain draft tests
│   ├── shuffle-draft/   # Shuffle draft tests
│   ├── bracket/         # Bracket display tests
│   ├── leagues/         # League tests
│   └── herodraft/          # HeroDraft multi-browser tests
├── fixtures/               # Test fixtures and auth helpers
│   ├── auth.ts             # Authentication fixtures
│   ├── herodraft.ts        # HeroDraft-specific fixtures
│   └── index.ts            # Re-exports all fixtures
├── helpers/                # Page objects and utilities
│   ├── utils.ts            # Shared utilities
│   ├── users.ts            # User card helpers
│   ├── tournament.ts       # TournamentPage class
│   ├── league.ts           # LeaguePage class
│   └── HeroDraftPage.ts    # HeroDraftPage class
└── global-setup.ts         # Pre-test data caching
```

## Running Tests

### By Category

```bash
# Navigation tests
just test::pw::spec navigation

# Tournament tests
just test::pw::spec tournament

# Draft tests
just test::pw::spec draft

# Bracket tests
just test::pw::spec bracket

# League tests
just test::pw::spec league

# Mobile responsive tests
just test::pw::spec mobile

# HeroDraft multi-browser tests
just test::pw::spec herodraft
```

### By Spec Pattern

```bash
# Run tests matching grep pattern
just test::pw::spec bracket

# Run tests matching pattern (not a file path)
just test::pw::spec navigation

# Run tests matching pattern
just test::pw::spec draft
```

### Debug Mode

```bash
# Run with Playwright Inspector
just test::pw::debug

# Open UI mode for visual debugging
just test::pw::ui
```

## Performance Optimization

### Local Parallel Execution

Tests run in parallel using 50% of CPU cores by default:

```bash
# Default (50% of CPUs)
just test::pw::headless

# Specify worker count
just test::pw::headless --workers=4

# Single worker for debugging
just test::pw::headless --workers=1
```

### CI Sharding

Tests are automatically sharded across 4 parallel CI runners:

```bash
# Run specific shard locally (for debugging CI issues)
just test::pw::headless --shard=1/4
just test::pw::headless --shard=2/4
just test::pw::headless --shard=3/4
just test::pw::headless --shard=4/4
```

### CI selection (`@cicd`)

Every CI Playwright job runs a `just test::pw::cicd-*` recipe, and those pass `--grep @cicd`: a test runs in CI only when `@cicd` is in its title or in an enclosing `describe` title.

```typescript
test.describe('League tabs (@cicd)', () => {
  test('loads the info tab by default', async ({ page }) => { /* ... */ });
});
```

Tag a test `@cicd` when it covers a feature that no other CI-run spec, Vitest or backend test covers. Tests that stay out of CI (slow and largely redundant, visual-only, manual) are listed in `frontend/tests/playwright/cicd-exclusions.json`, each with a `reason` naming what covers them instead. An entry without `titles` covers the whole file; with `titles` (`"Describe › test"`) only those tests. `just test::pw::cicd-coverage`, run by the Unit tests workflow, lists every e2e test per project with and without the CI filters and fails when one runs in no CI job and is not excluded. Statically skipped tests are ignored; an exclusion that no longer matches anything prints a warning.

### Projects

The Playwright config defines three projects:

| Project | Purpose | Parallelism |
|---------|---------|-------------|
| `chromium` | General E2E tests | Fully parallel |
| `mobile-chrome` | Mobile viewport tests | Fully parallel |
| `herodraft` | Multi-browser draft scenarios | Sequential |

### Full local run: two phases

`events-sequential`, `dota-lobby-sequential`, `org-features-sequential` and `herodraft` list `chromium` under `dependencies:`. In a single `npx playwright test` invocation one failed `chromium` test makes Playwright skip all of them, and the summary only says `N did not run`, with no reason given.

`just test::pw::headless` therefore runs two invocations: `--project=chromium` first, then the sequential projects with `--no-deps`. The sequential phase still runs after `chromium`, and it runs even when `chromium` has failures (it does not run when `chromium` exits with anything other than 0 or 1, such as 130 for Ctrl-C). Each phase gets its own run directory under `frontend/test-results/runs/`, and `test-results/latest` points at the sequential one. The recipe prints both exit codes and exits with the higher one.

A bare `just test::pw::run --project=...` keeps the dependencies, so a `chromium` failure there still skips the dependent projects.

### HeroDraft chat spec

`e2e/herodraft/herodraft-chat.spec.ts` (`@cicd`, `herodraft` project) covers team chat, `/all` chat and hero suggestions. Each test opens four headless contexts (team A captain, a team A member, team B captain and a spectator) on the shared `drafting_phase` draft and records every WebSocket frame they receive. Privacy checks first wait for an `/all` message to reach the outsiders, then assert that no frame they received contains the team message or a suggestion.

The team A member comes from `member_pks`, which `GET /api/tests/herodraft-by-key/<key>/` returns for each draft team (sorted pks of the tournament team's members). Pick a member that is not the captain and not on the other team rather than hard-coding a pk.

Run it on its own with a pattern anchored on `e2e/`, because the pattern is a regex on the absolute path:

```bash
just test::pw::spec 'e2e/herodraft/herodraft-chat\.spec' --project=herodraft
```

## Authentication

> **Full documentation:** See [Authentication Test Fixtures](auth/fixtures.md) for complete details on all login fixtures, usage examples, and how to add new test users.

### Login Fixtures

Tests use custom fixtures for authentication. All login fixtures are available in tests by importing from `../../fixtures`:

```typescript
import { test, expect } from '../../fixtures';
```

#### Available Login Fixtures

| Fixture | User | Purpose |
|---------|------|---------|
| `loginAdmin` | `kettleofketchup` | Site superuser with Steam ID. Full admin access. |
| `loginStaff` | `hurk_` | Site staff member. Staff-level access. |
| `loginUser` | `bucketoffish55` | Regular user. No Steam ID, basic access. |
| `loginUserClaimer` | `user_claimer` | User for testing claim/merge flow. Has same Steam ID as `claimable_profile`. |
| `loginOrgAdmin` | `org_admin_tester` | Organization admin (admin of org 1). |
| `loginOrgStaff` | `org_staff_tester` | Organization staff member (staff of org 1). |
| `loginLeagueAdmin` | `league_admin_tester` | League admin (admin of league 1). |
| `loginLeagueStaff` | `league_staff_tester` | League staff member (staff of league 1). |

#### Test Data Users (No Login)

These users exist in the test database but cannot log in (no Discord ID):

| User | Purpose |
|------|---------|
| `claimable_profile` | User with Steam ID but no Discord. Used to test claim/merge feature. Has same Steam ID as `user_claimer`. |

### Basic Usage

```typescript
test('admin can edit tournament', async ({ page, loginAdmin }) => {
  await loginAdmin();
  await page.goto('/tournament/1');
  // ... test admin functionality
});

test('staff can view stats', async ({ page, loginStaff }) => {
  await loginStaff();
  // ...
});

test('user can view tournament', async ({ page, loginUser }) => {
  await loginUser();
  // ...
});
```

### Organization/League Role Testing

```typescript
test('org admin can manage organization', async ({ page, loginOrgAdmin }) => {
  await loginOrgAdmin();
  await page.goto('/organizations/1');
  // ... test org admin functionality
});

test('league staff can view league', async ({ page, loginLeagueStaff }) => {
  await loginLeagueStaff();
  await page.goto('/leagues/1');
  // ...
});
```

### Claim Profile Testing

The `loginUserClaimer` fixture sets up two users with matching Steam IDs for testing the claim/merge feature:

```typescript
test('user can claim profile', async ({ page, loginUserClaimer }) => {
  // This login also ensures claimable_profile exists
  await loginUserClaimer();

  await page.goto('/users');
  // claimable_profile should show claim button
  // (same Steam ID, no Discord ID)
});
```

### Login As Specific User

For testing user-specific flows (e.g., captains):

```typescript
test('captain can make picks', async ({ page, loginAsUser }) => {
  // Login as user with PK 42
  await loginAsUser(42);
  await page.goto('/tournament/1');
  // ...
});
```

### Login By Discord ID

Discord IDs are stable across populate runs (unlike PKs):

```typescript
test('specific captain flow', async ({ context, loginAsDiscordId }) => {
  await loginAsDiscordId(context, '584468301988757504');
  // ...
});
```

## Page Objects

### TournamentPage

```typescript
import { TournamentPage, getTournamentByKey } from '../../fixtures';

test('tournament page loads', async ({ page, context }) => {
  const tournament = await getTournamentByKey(context, 'completed_bracket');
  const tournamentPage = new TournamentPage(page);

  await tournamentPage.goto(tournament.pk);
  await tournamentPage.clickTeamsTab();
  await tournamentPage.waitForTeamsToLoad();
});
```

### LeaguePage

```typescript
import { LeaguePage, getFirstLeague } from '../../fixtures';

test('league tabs work', async ({ page, context }) => {
  const league = await getFirstLeague(context);
  const leaguePage = new LeaguePage(page);

  await leaguePage.goto(league.pk, 'info');
  await leaguePage.clickTournamentsTab();
  await leaguePage.assertTabActive('tournaments');
});
```

### HeroDraftPage

```typescript
import { HeroDraftPage } from '../../helpers/HeroDraftPage';

test('draft flow', async ({ page }) => {
  const draftPage = new HeroDraftPage(page);

  await draftPage.waitForModal();
  await draftPage.assertWaitingPhase();
  await draftPage.clickReady();
  await draftPage.waitForPhaseTransition('rolling');
});
```

## Test Data

### Tournament Lookup

Tests should use key-based lookup instead of hardcoded IDs:

```typescript
// Good - dynamic lookup
const tournament = await getTournamentByKey(context, 'completed_bracket');
await page.goto(`/tournament/${tournament.pk}`);

// Bad - hardcoded ID
await page.goto('/tournament/1');
```

Available tournament keys (see [Test Tournaments](test-tournaments.md)):

- `completed_bracket` - Fully completed tournament with bracket
- `partial_bracket` - Tournament with some bracket games
- `pending_bracket` - Tournament with no bracket games
- `draft_captain_turn` - Draft waiting for captain pick
- `shuffle_draft_captain_turn` - Shuffle draft waiting for captain

### League Lookup

```typescript
// Get first available league
const league = await getFirstLeague(context);
await leaguePage.goto(league.pk, 'info');
```

## Writing Tests

### Best Practices

```typescript
import { test, expect, visitAndWaitForHydration } from '../../fixtures';

test.describe('Feature Name', () => {
  test.beforeEach(async ({ loginAdmin }) => {
    await loginAdmin();
  });

  test('should do something', async ({ page }) => {
    // Use helper for navigation with hydration wait
    await visitAndWaitForHydration(page, '/tournaments');

    // Prefer semantic locators
    await page.getByRole('button', { name: 'Create' }).click();

    // Use data-testid for custom elements
    await page.locator('[data-testid="tournament-name"]').fill('Test');

    // Explicit waits instead of arbitrary timeouts
    await page.waitForLoadState('networkidle');

    // Assertions
    await expect(page.getByText('Success')).toBeVisible();
  });
});
```

### Locator Priority

1. `page.getByRole()` - Accessibility-based (preferred)
2. `page.getByTestId()` - Explicit test hooks
3. `page.getByText()` - Visible text content
4. `page.locator()` - CSS/XPath fallback

### Avoid Arbitrary Waits

```typescript
// Bad - arbitrary timeout
await page.waitForTimeout(2000);

// Good - explicit wait for condition
await page.waitForLoadState('networkidle');
await expect(dialog).toBeVisible();
await page.waitForSelector('[data-testid="loaded"]');
```

## Debugging

### Where results go

Every local `just test::pw::*` run writes to a directory of its own,
`frontend/test-results/runs/<UTC stamp>-<pid>/`, so two runs in one worktree can
overlap without one wiping the other's output:

| Path | Contents |
|------|----------|
| `artifacts/` | Playwright's `outputDir`: per-test screenshots, traces, `error-context.md` |
| `report/` | HTML report |
| `run-logs/` | health-probe JSONL (and backend logs from `test::pw::headless-with-logs`) |

`frontend/test-results/latest` links to the newest run, and the recipe prints the
run's path when it starts. The 20 newest runs are kept (`DF_PW_KEEP_RUNS` changes
that). Set `DF_PW_RUN_DIR` to choose the directory yourself. CI, and a bare
`npx playwright test`, keep the flat `frontend/test-results/` and
`frontend/playwright-report/` that the workflow uploads.

### View Test Report

```bash
# Open the newest run's HTML report
just test::pw::report
# Or a given run's
just test::pw::report test-results/runs/<id>/report
```

### Trace Viewer

Failed tests automatically capture traces. View them:

```bash
npx playwright show-trace frontend/test-results/latest/artifacts/<test>/trace.zip
```

### Debug Mode

```bash
# Run with Playwright Inspector
just test::pw::debug

# Run specific test in debug mode
just test::pw::spec navigation --debug
```

### UI Mode

```bash
# Interactive UI for running and debugging tests
just test::pw::ui
```

## CI Integration

### GitHub Actions

Tests run automatically on push/PR with 4-way sharding:

```yaml
strategy:
  matrix:
    shard: [1, 2, 3, 4]
steps:
  - run: just test::pw::headless --shard=${{ matrix.shard }}/4
```

### Artifacts

On failure, CI uploads:

- `playwright-report-{shard}` - HTML report per shard
- `playwright-test-results-{shard}` - Screenshots, videos, traces
- `playwright-report-merged` - Combined report from all shards

## Comparison: Playwright vs Cypress

| Feature | Playwright | Cypress |
|---------|------------|---------|
| Parallel execution | Native | Plugin required |
| Multi-browser | Single test file | Separate runs |
| Auto-waiting | Built-in | Built-in |
| Network mocking | `page.route()` | `cy.intercept()` |
| Cross-origin | Supported | Limited |
| Mobile emulation | Native | Plugin required |
