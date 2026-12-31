# Feature-Isolated Test Data

Each feature's E2E tests MUST use dedicated test data. Never reuse another feature's org/league/tournament.

## Why

- Parallel test execution can corrupt shared state
- Adding/modifying data for one feature can break another's assertions
- Debugging failures is harder when test data is entangled

## Pattern (4 Steps)

### Step 1: Data Definitions (`backend/tests/data/`)

Create entities with unique PKs and identifiers:

```python
# organizations.py
CSV_ORG: TestOrganization = TestOrganization(
    pk=3,                          # Unique PK (check existing: DTX=1, Test=2)
    name="CSV Import Org",         # Unique name
    description="Isolated organization for CSV import E2E tests.",
    timezone="America/New_York",
)
CSV_ORG_NAME = CSV_ORG.name

# leagues.py
CSV_LEAGUE: TestLeague = TestLeague(
    pk=3,                          # Unique PK
    name="CSV Import League",
    steam_league_id=17931,         # Unique (DTX=17929, Test=17930)
    organization_names=["CSV Import Org"],
)

# tournaments.py
CSV_IMPORT_TOURNAMENT: TestTournament = TestTournament(
    name="CSV Import Tournament",
    league_name="CSV Import League",
    teams=[],                      # Empty if feature populates its own
)

# users.py (if needed)
CSV_IMPORT_USERS: list[TestUser] = [
    TestUser(pk=2000, ...),        # Unique PK range (check existing ranges)
]
```

Export all from `backend/tests/data/__init__.py`.

### Step 2: Populate Function (`backend/tests/populate/`)

Create `populate_{feature}.py`:

```python
def populate_{feature}_data(force=False):
    # 1. Create org
    org, _ = Organization.objects.update_or_create(name=FEATURE_ORG.name, defaults={...})

    # 2. Create league
    league, _ = League.objects.update_or_create(steam_league_id=FEATURE_LEAGUE.steam_league_id, defaults={...})

    # 3. Create tournament (if needed)
    tournament, _ = Tournament.objects.update_or_create(name=FEATURE_TOURNAMENT.name, defaults={...})

    # 4. Grant admin access (so E2E tests can log in)
    admin = CustomUser.objects.filter(pk=ADMIN_USER.pk).first()
    if admin and admin not in org.admins.all():
        org.admins.add(admin)

    # 5. Create feature-specific users (if needed)
    # 6. Generate fixture files (if needed, with PermissionError guard for Docker)
```

Wire into `populate_all()` in `__init__.py` (imports + function call + `__all__`).

### Step 3: Fixture Files (Optional)

For static test data (CSVs, images, etc.):
- Commit to `frontend/tests/playwright/fixtures/{feature}/`
- Populate function can regenerate but must handle Docker gracefully:

```python
try:
    os.makedirs(fixture_dir, exist_ok=True)
    # write files...
except PermissionError:
    print("Skipping fixture generation (Docker container can't write to frontend volume)")
    return
```

### Step 4: E2E Tests Look Up by Name

Never hardcode PKs. Find entities by name via API:

```typescript
// GOOD
const orgsResp = await context.request.get(`${API_URL}/organizations/`);
const csvOrg = orgs.find((o: { name: string }) => o.name === 'CSV Import Org');
await visitAndWait(page, `/organizations/${csvOrg.pk}/`);

// BAD
await visitAndWait(page, '/organizations/3/');  // Fragile!
```

## Current PK Allocations

| Entity | PK Range | Feature |
|--------|----------|---------|
| Org | 1 | DTX (main) |
| Org | 2 | Test (basic E2E) |
| Org | 3 | CSV Import |
| Org | 4 | Demo CSV |
| Org | 5 | User Edit |
| Org | 6 | Shuffle Tie |
| Org | 7 | Events |
| League | 1 (steam=17929) | DTX |
| League | 2 (steam=17930) | Test |
| League | 3 (steam=17931) | CSV Import |
| League | 4 (steam=17932) | Demo CSV |
| League | 5 (steam=17933) | User Edit |
| League | 6 (steam=17934) | Shuffle Tie |
| League | 7 (steam=17935) | Events |
| Users | 1000-1099 | Site-level + roles (admin, staff, regular, claim, org roles, league roles) |
| Users | 2000-2099 | CSV Import (2000-2004) + User Edit (2050-2058) |
| Users | 3000-3019 | Tournament 38 real users |
| Users | 4000-4019 | Shuffle Tie (4 captains + 16 players) |
| Users | 5000-5020 | Events (admin + 20 players) |
| Users | 6000-6003 | Org Delete |
| Users | 7200-7233 | dota_lobby (5 roles + rostered players; Steam account IDs 307000000 + offset) |
| Org | 30-32 | Tournament discovery (home / away / open signups) |
| Org | 40-42 | Org locked features (unlocked / locked / private members) |
| League | 30-32 (steam=17950-17952) | Tournament discovery (home / away / open signups) |
| League | 40-42 (steam=17941-17943) | Org locked features |
| Users | 7300-7319 | Org locked features (8 roles + 10 Discord-linked players) |
| Tournament | 260-263 | Org locked features (past tournaments in league 40) |
| Users | 1100 | Tournament discovery (`discovery_member`, member of org 30 only). Exception: sits just past the 1000-1099 roles range instead of a fresh 1000-increment block |
| Tournament | 900-906 | Tournament discovery (live, future, past and stale rows; 2099 / 2020 dates). 906 belongs to org 32 and its source event "Discovery Open Signups Event" (keyed by name, pk auto-assigned) is SIGNUPS_OPEN |
| Org / League | 50 (steam=17944) | Per-game org MMR ("Game MMR Org" / "Game MMR League"). Created by a late step of `populate_all` |
| Users | 8000-8007 | Per-game org MMR: 8000-8004 read-only display, 8005 owned by `game-org-mmr` (b), 8006 by (a) (edit user), 8007 approve user (Deadlock rank "Phantom 4 (e2e)") |
| Org | 60 | Signup history ("Signup History Org", no league). Created by the second-to-last step of `populate_all`; its "Signup History Event" (pk auto-assigned) gets real ledger entries through the events services |
| Users | 9000-9006 | Signup history: 9000 org admin, 9001-9005 members, 9006 non-member outsider (Steam account IDs 309000000 + pk, Discord IDs 900000000000000000 + pk) |
| Org / League | 65 (steam=17945) | MMR update requests ("MMR Requests Org" / "MMR Requests League", `/api/tests/mmr-requests/reset/`) |
| Users | 8200-8205 | MMR update requests: 8200-8202 members, 8203 org staff, 8204 league staff, 8205 outsider (Discord IDs 820000000000000000 + pk) |
| Users | 9400-9401 | Signup delivery (`signup-repost-queue`): 9400 org staff, 9401 member of "Signup Delivery Test Org" (auto pk) |
| Users | 9450-9451 | Friend ID held signups (`signup-friend-id`): deleted and recreated by every setup call, so no other fixture may use them |
| Org | 63-64 | Organization promotion credit ("Org Promotion Credit" with guild 950000000000000001, one inbound `promotion:import` connection and an upcoming event; 64 is an untouched control org) |
| Users | 9600-9603 | Organization promotion credit: 9600 admin, 9601 promoter, 9602 contact target, 9603 non-member outsider (Discord IDs 950000000000001000 + offset) |
| Org | 91 | Actionable signup refusals ("Signup Refusals Org", `/api/tests/signup-refusals/reset/`) |
| Users | 9650-9655 | Actionable signup refusals: 9650 host, 9651-9655 one player per scenario |
| Org | 95 | Eligibility UI (#1278, `tests.data.eligibility_ui`) |
| Users | 9900-9903 | Eligibility UI (#1278): 9900 host, 9901-9903 one player per scenario |
| Org | 96 | Members-only signups ("Members Only Org", `/api/tests/members-only-signups/reset/`) |
| Users | 9660-9661 | Members-only signups: 9660 host, 9661 non-member |
| Org | 97 | Staff placement overrides ("Staff Placement Org", `/api/tests/staff-placement/reset/`, #508) |
| Users | 9670-9672 | Staff placement overrides: 9670 host, 9671 eligible member, 9672 non-member without a Steam ID |
| Org | 104-106 | Organization themes (`tests.data.org_theme`): 104 themed and 105 without a theme are read-only; 106 is the only one a spec may edit (`/api/tests/org-theme/reset/`) |
| Users | 9730-9731 | Organization themes: 9730 admin and 9731 staff of orgs 104 and 106 |
| League | by name (steam=17990-17991) | Organization themes: "Theme Showcase League" / "Theme Plain League", auto pks |
| Tournament | 950 | Discord Activity bracket ("Activity Bracket Test", DTX League, match ids 9000000601+). Created by the last `populate_all` step; `create_dyn_tournaments` skips it (`OWN_STEP_CONFIG_PKS`) |
| Org / League / Tournaments | by name | Immutable team history (`immutable-team-history`): "Team History Org" / "Team History League" (steam=17980) and three "Immutable Team History ..." tournaments, all auto pks, users by `th_` username. Last `populate_all` step |
| Users | 9500-9501 | Immutable team history: the two members deleted and recreated on every reset (fixed pks so resets never walk the pk sequence) |
| Org / League | by name | dota_lobby: "Lobby Test Org" / "Lobby Test League" (steam=17940, the simulator's bots administer it). Created after every fixed-pk step in `populate_all` except tournament discovery, which runs last; pks auto-assigned |

When adding new features, pick the next available 1000-increment PK range.
