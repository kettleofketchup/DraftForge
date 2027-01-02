# Auth Roles and Permission Matrix

This page is the **single source of truth** for the permission contract
across the roles in DraftForge. The matrix here mirrors what the
Playwright role-matrix tests enforce at runtime — if a row here drifts
from a row there, the tests fail (or you have a documentation bug).

> **Centralised contract.** When changing a UI gate, update:
>
> 1. The relevant hook in
>    [`frontend/app/hooks/usePermissions.ts`][hooks]
> 2. The matching backend helper in
>    [`backend/org/permissions.py`][permissions] (org roles),
>    [`backend/league/permissions.py`][permissions-league] (league roles and
>    lobby Steam league IDs),
>    [`backend/tournament/permissions.py`][permissions-tournament]
>    (tournament and game checks) or
>    [`backend/events/permissions.py`][permissions-events] (event staff)
> 3. The expectations in the matrix spec under
>    [`frontend/tests/playwright/e2e/auth/`][matrix]
> 4. The corresponding row in this document
>
> Any one of those four out of sync produces silent permission drift.

## The Roles

| Role          | Test fixture                      | Test user pk | Defining attribute                                                      |
| ------------- | --------------------------------- | -----------: | ----------------------------------------------------------------------- |
| `siteAdmin`   | `loginAdmin()`                    |         1001 | `is_superuser=True`                                                     |
| `siteStaff`   | `loginStaff()`                    |         1002 | `is_staff=True`, `is_superuser=False`                                   |
| `orgOwner`    | `loginAuthMatrixOrgOwner()`       |         1095 | `Organization.owner` FK (Auth Matrix Test Org, pk=8) — NOT in `admins`  |
| `orgAdmin`    | `loginAuthMatrixOrgAdmin()`       |         1090 | In `Organization.admins` (Auth Matrix Test Org, pk=8)                   |
| `orgStaff`    | `loginAuthMatrixOrgStaff()`       |         1091 | In `Organization.staff` (Auth Matrix Test Org, pk=8)                    |
| `orgMember`   | `loginAuthMatrixOrgMember()`      |         1092 | `OrgUser` row only, no admin/staff role                                 |
| `promoter`    | `loginAuthMatrixOrgPromoter()`    |         1096 | In `Organization.promoters` (Auth Matrix Test Org, pk=8); Promotion stays locked there |
| `leagueAdmin` | `loginAuthMatrixLeagueAdmin()`    |         1093 | In `League.admins` (Auth Matrix League, pk=9)                           |
| `leagueStaff` | `loginAuthMatrixLeagueStaff()`    |         1094 | In `League.staff` (Auth Matrix League, pk=9)                            |
| `anonymous`   | _(none — fresh context)_          |            — | No session                                                              |

`orgOwner` is intentionally **not** in the `admins` M2M — only on the
`Organization.owner` FK. This lets the matrix verify the owner-implies-
admin cascade in `useIsOrganizationAdmin` / `has_org_admin_access`
independently of admin-set membership. The expectation is that
`orgOwner` matches `orgAdmin` everywhere except where the cascade can't
fire because of upstream store state (see the Edit User tournament row
below).

The non-site roles use **isolated** users + org + league (Auth Matrix
Test Org pk=8, Auth Matrix League pk=9) created by
`populate_auth_matrix_data`. Other suites must NOT touch these
entities — they exist purely to lock the role-context matrix. This
mirrors the feature-isolation rule in
`.claude/skills/testing/references/feature-isolation.md`.

The hierarchy is **site admin > org owner ≥ org admin > org staff >
league admin > league staff > org member > anonymous**. Each tier
inherits the abilities of the tiers below it (the bypass is implemented
in the `useIs*` hooks), **except** that staff roles do not cascade
upward into admin abilities — a league admin is _not_ an org admin and
an org staffer is _not_ an org admin.

`promoter` is not part of that chain. It is an org-scoped side role
that only grants Promotion access: above org member, below org staff.
League admins and league staff do not inherit it; the backend
`has_org_promoter_access` (with Promotion switched on) accepts site
admins and the org's owner, admins, staff and promoters, nobody else. No `useIs*` hook implements
it: the frontend reads `can_use_promotion` from the org detail through
`useOrgFeatureAccess`.

Org owner and org admin are at the same logical tier — the permission
helpers treat them identically. They're distinct only at the data
model level: `Organization.owner` is a FK to one user, `Organization.admins`
is a M2M of zero-or-more users. The owner can't be removed; admins can.

## Site-Admin Cascade

`is_staff` and `is_superuser` are both treated as site-level admin. Both
the frontend hooks (`useIsOrganizationAdmin`, `useIsOrganizationStaff`,
`useIsLeagueAdmin`, `useIsLeagueStaff`) and the backend helpers
(`has_org_admin_access`, `has_league_admin_access`) short-circuit on
`is_staff || is_superuser` _before_ the entity-null guard. That means a
site admin can edit tournaments, declare winners on bracket nodes, and
generate brackets even when the tournament has no league or its org
hasn't loaded yet.

## Create-Action Matrix

The five entry points locked by `e2e/auth/create-gates.spec.ts`.
✓ = button visible to that role; ✗ = button hidden.

|                              | siteAdmin | siteStaff | orgOwner | orgAdmin | orgStaff | orgMember | promoter | leagueAdmin | leagueStaff | anonymous |
| ---------------------------- | :-------: | :-------: | :------: | :------: | :------: | :-------: | :------: | :---------: | :---------: | :-------: |
| Create Organization          |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✓     |    ✓     |      ✓      |      ✓      |     ✗     |
| Create League (org-detail)   |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✗      |      ✗      |     ✗     |
| Create Event (org-detail)    |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✗      |      ✗      |     ✗     |
| Create Event (`/events`)     |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✗      |      ✗      |     ✗     |
| Create Tournament            |     ✓     |     ✓     |    ✗     |    ✗     |    ✗     |     ✗     |    ✗     |      ✗      |      ✗      |     ✗     |

**Why some rows look this way:**

- **Create Organization** is the most permissive — any signed-in account
  can spin up its own org. The hook `useIsLoggedIn` plus
  `IsAuthenticated` on the backend `OrganizationView.create`.
- **Create League** and **Create Event** track `useIsOrganizationStaff` —
  events are operational, not governance, so staff get the gate. Both
  the org-detail tabs and `/events?organization=X` use the same hook.
- **Create Tournament** uses `canCreateTournament` in
  `~/lib/tournamentPermissions.ts`: `is_staff` only, matching `IsStaff` on
  `/api/tournament/register`, the endpoint the Create dialog posts to. A
  superuser without `is_staff` does not see the button, because that
  endpoint would reject them with 403. Org and league roles can't create
  tournaments.
- **"Your organizations"** on `/tournaments` is not a permission gate.
  It reads `member_organization_ids` from `/api/current_user`: the
  organizations the user is a member of (`OrgUser`), admins or staffs,
  plus the organizations of leagues the user admins or staffs
  (`org/membership.py`). Tournaments from those organizations list first.

## My Events Panel (home page)

Who sees the [My events panel](../../features/events.md#my-events-on-the-home-page)
and which buttons it offers. The data comes from `GET /api/events/managed/`
(`backend/events/managed.py`).

| Role | Panel | Edit | Complete | Create |
| ---- | :---: | :--: | :------: | :----: |
| Org owner, org admin | ✓ | ✓ | ✓ | ✓ |
| Org staff | ✓ | ✓ | ✗ | ✓ |
| League admin, league staff | ✓ | ✗ | ✗ | ✗ |
| Site admin with an org or league role | ✓ | ✓ | ✓ | org role only |
| Site admin with no such role | ✗ | ✗ | ✗ | ✗ |
| Event host or helper, promoter, org member, anonymous | ✗ | ✗ | ✗ | ✗ |

- The [site-admin cascade](#site-admin-cascade) does not open the panel or add
  events to it. It only adds Edit and Complete on the events a real role
  already lists.
- Everyone who sees the panel gets the other next-step buttons (Open Signups,
  Start Roll Call, Open Roll Call, Open Tournament) on its events.
- Create is offered only when the panel has no active events, for
  organizations where the viewer is owner, admin or staff.
- **Departed members:** someone who has left an organization (an inactive
  `OrgUser`) loses what its staff role and its leagues' roles gave them here,
  even if they are still listed in those roles. The organization's owner and
  admins keep access.

## Edit + Bracket Matrix

The ten entry points locked by `e2e/auth/edit-and-bracket-gates.spec.ts`.

|                                        | siteAdmin | siteStaff | orgOwner | orgAdmin | orgStaff | orgMember | promoter | leagueAdmin | leagueStaff | anonymous |
| -------------------------------------- | :-------: | :-------: | :------: | :------: | :------: | :-------: | :------: | :---------: | :---------: | :-------: |
| Org Users tab (not private)            |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✓     |    ✓     |      ✓      |      ✓      |     ✗     |
| Edit User (org members tab)            |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✗      |      ✗      |     ✗     |
| Edit User (tournament players tab)     |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |   ✓ (MMR)   |   ✓ (MMR)   |     ✗     |
| Add Player (tournament players tab)    |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✓      |      ✓      |     ✗     |
| Generate Bracket                       |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✓      |      ✓      |     ✗     |
| Set Bracket Match Winner               |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✓      |      ✓      |     ✗     |
| Start Hero Draft (bracket)             |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✓      |      ✓      |     ✗     |
| Link Steam Match (bracket)             |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✓      |      ✓      |     ✗     |
| Edit Tournament (detail page)          |     ✓     |     ✓     |    ✓     |    ✓     |    ✓     |     ✗     |    ✗     |      ✓      |      ✓      |     ✗     |
| Delete Tournament (detail page)        |     ✓     |     ✓     |    ✗     |    ✗     |    ✗     |     ✗     |    ✗     |      ✗      |      ✗      |     ✗     |

**Why some rows look this way:**

- **Org Users tab** follows `GET /api/organizations/<pk>/users/`, gated by
  `can_view_org_members`: the org staff tier, admins and staff of any league
  in the org (no OrgUser needed), and plain org members. When an org admin
  turns on **Private members list** (`members_private`), plain members lose
  access; everyone else keeps it. The check is one uncached query. The org
  detail and PATCH/PUT responses carry a per-viewer `can_view_members` flag
  plus `members_viewer_pk`, the viewer it was computed for; the frontend
  (`useMemberAccess`) hides the tab from the flag and, when the signed-in
  viewer changes without a reload, drops member data and refetches instead
  of acting on a flag computed for someone else. The league Users tab
  (`GET /api/leagues/<pk>/users/`, gated by `can_view_league_members`) uses
  the linked org's rule (so staff of a sibling league count), or league staff
  for a league without an org. The league's own members always see its list,
  even when the org list is private. Event signups blank `org_user_mmr`,
  `org_user_game_mmrs`, `self_reported_rank`, `self_reported_rank_date` and
  `user_data.mmr_game_type` for viewers outside the org rule. For those viewers
  `suggested_mmr` / `suggested_mmr_range` are never derived from the org MMR
  (they fall back to the self-reported value or the default).
- **Edit User (org members tab)** uses `useIsOrganizationStaff(currentOrg)`
  via the UserCard's org-scoped editScope — staff-permissive.
- **Edit User (tournament players tab)** resolves to league scope via
  `resolveEditScope`. A league-scoped save goes through the parent org's
  OrgUser endpoint (`update_org_user`). Site staff and admins/staff of the
  parent org edit every field. League admins and league staff edit **org MMR
  only**, and only for players of a tournament in their league: the frontend
  adds the store tournament to the scope (`useTournamentEditScope`) when the
  player is in it, the form shows just the MMR fields, and the PATCH carries
  `?tournament_id=`. The backend accepts that only when the user staffs the
  tournament's league, the tournament is in this org, the player is one of
  its users, and the body holds nothing but `game_mmrs` / `mmr` /
  `mmr_game_type`. The Player Profile modal uses the same check.
- **Tournament management** (Add Player, Generate Bracket, Set Winner, Start
  Hero Draft, Link Steam Match, team-draft lobby Start/Force start, draft
  moderation, captains, Edit Tournament) uses `useCanManageTournament` /
  `canEditTournament` (`~/hooks/useCanManageTournament.ts`,
  `~/lib/tournamentPermissions.ts`), computed from the user's id lists
  (`admin_league_ids`, `staff_league_ids`, `admin_organization_ids`,
  `staff_organization_ids`). It mirrors the backend's `can_edit_tournament`:
  site staff, admins and staff of the tournament's league, or admins and
  staff of the league's organization. A tournament with no league belongs to
  its own organization, or, when that is not set, the organization of the
  event that created it (`organization_pk`), so that org's admins
  and staff manage it; league roles don't apply there. In the edit
  dialog, moving the tournament to another league needs admin access to
  both leagues, and only site staff can clear the league. The dialog's
  Discord Activity tab reads `/api/tournaments/<pk>/discord-logs/`, which
  uses the same `CanEditTournament` gate.
- **Start Hero Draft**: `POST /api/games/<pk>/create-herodraft/` needs
  tournament management access or a captain of one of the game's teams; only
  managers may assign the game's teams through it, and only teams of the same
  tournament.
- **Delete Tournament** stays site staff (`is_staff || is_superuser`), even
  though the backend `destroy` action uses `CanEditTournament`.

## Promoter and Locked Features

`promoter` is a member of `Organization.promoters`. The role only does anything while
the org's **Promotion** feature is unlocked: then it opens the Promotion dashboard and
nothing else. In the auth matrix org (pk=8) Contributions, Promotion and Conduct all stay
**locked**, so the `promoter` column above reads the same as `orgMember`. For a private
member list a promoter also counts as a plain member.

The locked-feature gates are checked against the dedicated org-features test data
(orgs 40-42, users 7300-7307; see
[Organization Locked Features](../../features/organization-locked-features.md)) by the
backend permission tests (`org/tests/test_features_api.py`, `test_promoters.py`,
`test_contributions_api.py`, `test_promotion_api.py`, `test_conduct_api.py`,
`events/tests/test_event_staff_api.py`) and the Playwright specs in
`frontend/tests/playwright/e2e/org-features/`, which log in with
`loginOrgFeatures(context, role)`.

| Action | Who | Switch |
| ------ | --- | ------ |
| Unlock or lock a feature, see payment notes | site admin | — |
| Add or remove promoters | org owner, admin | Promotion |
| Write promo templates | org staff and above | Promotion |
| Use the Promotion dashboard, mark sent | promoter and above (`has_org_promoter_access`) | Promotion |
| Undo a send | its sender while still a promoter, or org staff and above | Promotion |
| Edit point values, rescore, manual awards, full ledger | org owner, admin | Contributions |
| Leaderboard rows and member breakdowns | `can_view_org_members`, plus the viewer's own row | Contributions |
| Org-wide contribution total | anyone | Contributions |
| Assign host/helpers, Complete event | org owner, admin (`has_org_admin_access`) | none |

Site admins pass every row through the usual cascade, but a site admin with no org role
earns no points from promo sends. A denial from a switched endpoint is a `403` with
`code: "feature_locked"` (switch off, checked first) or `code: "not_permitted"` (role);
the axios interceptor skips the "Session expired" toast for both. The frontend reads
the per-viewer flags on the org detail (`can_use_promotion`,
`can_manage_promotion_templates`, `can_manage_promoters`, `can_view_contributions`,
`can_view_contributors`, `can_manage_contributions`, `can_view_conduct`,
`can_view_own_conduct`, `can_view_conduct_details`, `can_manage_conduct`) through
`useOrgFeatureAccess`, and
`user_can_manage_event_staff` on the event payload.

### Conduct

| Action | Who | Switch |
| ------ | --- | ------ |
| Edit conduct settings (scoring, late cancel, visibility, enforcement) | org owner, admin | Conduct |
| Conduct ranking (public) | anyone; ranked rows need `can_view_org_members`, others see their own row | Conduct |
| Conduct ranking (private) | org staff and above; members see only their own row; non-members `not_permitted` | Conduct |
| A member's attendance history | the member themselves, or org staff and above | Conduct |
| Staff reasons and editor on history rows | org staff and above | Conduct |
| Attendance panel: view and edit outcomes, add walk-ins | event staff (`has_event_staff_access`: org staff and above, or league staff of the event's league) | Conduct |
| Turnout forecast and show-rate badges | event staff | Conduct |
| Override Block or Require approval | whoever may staff-add or approve the signup | Conduct |

The event page shows the forecast, badges and Attendance panel when the event payload's
`user_can_manage` is true and the event's org has `conduct` in `features`.

### Leadership

| Action | Who | Switch |
| ------ | --- | ------ |
| Edit leadership settings, point values and traits; delete an unscored trait | org owner, admin | Leadership |
| List traits | org members, org staff and above | Leadership |
| See own pending and past reviews (`reviews/mine/`) | org members | Leadership |
| Submit, edit or withdraw a captain review | teammates in the captain's rater pool, while the window is open | Leadership |
| Leadership leaderboard rows | org staff and above, or members who pass `can_view_org_members` when the board is public; members always get their own row | Leadership |
| A captain's rating summary | the captain, org staff and above, or members when the board is public | Leadership |
| A captain's per-event history | the captain (released events only) and org staff and above (unreleased events too, never for their own) | Leadership |
| See raters, void and restore reviews | org owner, admin, staff, site staff, except on reviews of themselves | Leadership |
| Release captain review results (when the org requires staff release) | org owner, admin, staff, site staff, except their own results | Leadership |

## Adding a New Gate

1. Pick the right hook in `usePermissions.ts` — or add one if none fits
   (and document it in this page).
2. Apply the hook to the JSX gate. If the action also has a backend
   endpoint, make sure the backend's permission cascade lines up with
   the frontend hook's convention (site admin bypass, owner-counts-as-
   admin, etc.).
3. Add a `data-testid` to the gated button.
4. Append a row to whichever spec in `e2e/auth/` covers the action.
5. Update the matrix table in this page.

## Adding a New Role

The fixture file is `frontend/tests/playwright/fixtures/role-contexts.ts`.
A new role requires:

- A `TestUser` in `backend/tests/data/users.py` and the corresponding
  populate function in `backend/tests/populate/users.py`.
- A `/api/tests/login-<role>/` view in `backend/tests/test_auth.py` and
  URL entry in `backend/tests/urls.py`.
- A login fixture in `frontend/tests/playwright/fixtures/auth.ts`.
- An entry in `ROLE_NAMES` and `ROLE_LOGINS` in `role-contexts.ts`.
- An expectation column in **every** matrix table — both in this page
  and in `e2e/auth/*.spec.ts`.

If the new role scopes to an org or league, **wire it into the
auth-matrix org/league**, not DTX — keep the isolation intact. The
relevant populate file is `backend/tests/populate/auth_matrix.py`.

## Isolation Guarantees

The auth matrix owns:

| Resource                            |   pk | Created by                          |
| ----------------------------------- | ---: | ----------------------------------- |
| Auth Matrix Test Org                |    8 | `populate_auth_matrix_data`         |
| Auth Matrix League                  |    9 | `populate_auth_matrix_data`         |
| Auth Matrix No Bracket (tournament) |  200 | `populate_auth_matrix_data`         |
| Auth Matrix Pending Bracket         |  201 | `populate_auth_matrix_data`         |
| Auth Matrix Completed Bracket       |  202 | `populate_auth_matrix_data`         |
| `auth_matrix_org_owner` user        | 1095 | `populate_test_auth_users` + wiring |
| `auth_matrix_org_admin` user        | 1090 | `populate_test_auth_users` + wiring |
| `auth_matrix_org_staff` user        | 1091 | `populate_test_auth_users` + wiring |
| `auth_matrix_org_member` user       | 1092 | `populate_test_auth_users` + wiring |
| `auth_matrix_org_promoter` user     | 1096 | `populate_test_auth_users` + wiring |
| `auth_matrix_league_admin` user     | 1093 | `populate_test_auth_users` + wiring |
| `auth_matrix_league_staff` user     | 1094 | `populate_test_auth_users` + wiring |

Tournament pks land in the 200s (rather than 10–12) to sit clear of the
auto-incremented range used by other populate steps — the bracket
tournaments that DTX/Test Org create take pk 7+ via autoincrement, so
the explicit-pk creates in the auth-matrix step would collide if they
re-used the same range.

Other suites must not touch any of these. Conversely, the matrix
must not depend on DTX, league/org admins outside of this set, or
shared bracket tournaments — those are owned by their respective
feature suites.

## Related Files

| Concern                          | File                                                                                  |
| -------------------------------- | ------------------------------------------------------------------------------------- |
| Frontend permission hooks         | `frontend/app/hooks/usePermissions.ts`                                                |
| Backend org permission helpers    | `backend/org/permissions.py`                                                          |
| Backend league permission helpers | `backend/league/permissions.py`                                                       |
| Backend tournament/game checks    | `backend/tournament/permissions.py`                                                   |
| Backend event staff check         | `backend/events/permissions.py`                                                       |
| User serializer (role memberships)| `backend/user/serializers.py` (`UserSerializer`)                                       |
| Playwright role fixture           | `frontend/tests/playwright/fixtures/role-contexts.ts`                                 |
| Login endpoints                   | `backend/tests/test_auth.py`, `backend/tests/urls.py`                                 |
| Test users                        | `backend/tests/data/users.py`                                                         |
| Create-action matrix              | `frontend/tests/playwright/e2e/auth/create-gates.spec.ts`                        |
| Edit + bracket matrix             | `frontend/tests/playwright/e2e/auth/edit-and-bracket-gates.spec.ts`              |
| Locked-feature gates              | `backend/org/feature_errors.py`, `frontend/tests/playwright/e2e/org-features/`      |

[hooks]: https://github.com/kettleofketchup/DraftForge/blob/main/frontend/app/hooks/usePermissions.ts
[permissions]: https://github.com/kettleofketchup/DraftForge/blob/main/backend/org/permissions.py
[permissions-league]: https://github.com/kettleofketchup/DraftForge/blob/main/backend/league/permissions.py
[permissions-tournament]: https://github.com/kettleofketchup/DraftForge/blob/main/backend/tournament/permissions.py
[permissions-events]: https://github.com/kettleofketchup/DraftForge/blob/main/backend/events/permissions.py
[matrix]: https://github.com/kettleofketchup/DraftForge/tree/main/frontend/tests/playwright/e2e/auth
