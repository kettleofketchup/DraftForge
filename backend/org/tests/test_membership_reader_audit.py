import re
from pathlib import Path
from typing import Literal

from django.test import SimpleTestCase

AUDIT: dict[str, Literal["A", "H", "I", "G"]] = {
    "draft/serializers/hero.py": "H",  # Retained draft roster display.
    "events/discord/_shared.py": "I",
    "events/discord/friend_id.py": "I",  # Re-entry modal prefill, as _shared.py.
    "events/eligibility/context.py": "A",
    "events/eligibility/membership.py": "A",  # Members-only signups: departed members are not members.
    "events/rosters/metrics.py": "H",  # Gate values are skill data; eligibility gates membership.
    "events/rosters/maybe.py": "H",  # A Maybe-only restriction holds whatever the membership state.
    "events/signups/serializers.py": "H",  # Existing signups show their retained profile.
    "events/signups/lifecycle.py": "I",
    "events/views/__init__.py": "I",
    "events/views/internal.py": "H",  # Repeater subscription identity, not authorization.
    "events/signups/views.py": "I",
    "events/signups/friend_id.py": "A",  # Departed members recheck the signup like non-members.
    "events/signups/on_behalf.py": "A",  # Only current members sign up others.
    "events/signups/transfer.py": "A",  # Recipient must be a current member; override never reactivates.
    "league/views_admin_team.py": "G",
    "league/views.py": "H",  # Count belongs to retained LeagueUser memberships.
    "lobby/services.py": "A",  # Lobby chat admins leave out departed staff, as org.permissions.
    "org/accounts.py": "H",  # Account deletion locks all historical memberships.
    "org/api_connections/identity.py": "H",  # Identity reconciliation must retain checkpoints.
    "org/api_connections/mmr_delivery.py": "A",
    "org/api_connections/mutations.py": "H",  # Shared lock primitive includes historical mutations.
    "org/api_connections/orchestration.py": "A",  # Current-member snapshot and request budget.
    "org/api_connections/pull.py": "A",  # Snapshot active; _commit skips rows deactivated mid-run.
    "org/api_tokens/sync.py": "A",
    "org/conduct/adapter.py": "A",
    "org/conduct/attendance.py": "H",  # Attendance history.
    "org/conduct/capture.py": "I",
    "org/conduct/finalize.py": "I",
    "org/conduct/leaderboard.py": "A",  # Ranked rows are current members; scores keep history.
    "org/conduct/views.py": "A",  # Private-board gate needs active; member detail and attendance capture stay H.
    "org/contributions/queries.py": "A",  # Leaderboard rows active; own ledger and totals stay H.
    "org/contributions/services.py": "A",
    "org/contributions/views.py": "H",  # Member detail returns retained ledger; not member authorization.
    "org/discord_names.py": "A",  # Name sync targets active rows; nickname reset clears all.
    "org/discord_sync/access.py": "A",
    "org/discord_sync/candidates.py": "A",  # Active members plus scoped role-only identities.
    "org/discord_sync/runs.py": "G",  # Fenced lifecycle writes lock active and departed rows.
    "org/discord_sync/downstream.py": "H",  # Invalidate and refresh deactivated rows too.
    "org/discord_sync/lifecycle.py": "G",
    "org/discord_sync/gates.py": "G",
    "org/display_names.py": "H",  # Display identities on retained records.
    "org/integration/contacts.py": "H",  # Receipt identity; dispatch pauses inactive recipients.
    "org/integration/dispatch.py": "A",
    "org/integration/lifecycle.py": "H",  # Account merge preserves receipt associations.
    "org/integration/outbox.py": "H",  # Immutable historical contact payload; dispatch checks activity.
    "org/integration/points.py": "H",  # Attribution for past contacts.
    "org/integration/policy_reconciliation.py": "H",  # Predicts points.py credit, which counts every membership.
    "org/leadership/adapter.py": "A",  # Viewer membership and leaderboard rows.
    "org/leadership/lifecycle.py": "H",  # Historical captain snapshots.
    "org/leadership/maintenance.py": "H",  # Retained review/leadership ownership detection.
    "org/leadership/review_dm.py": "A",  # DM rater must be current; snapshot teammates stay H.
    "org/leadership/views.py": "A",  # Member-only review endpoints need active; member detail stays H.
    "org/membership.py": "A",
    "org/mmr.py": "H",  # Historical MMR values and mutation primitives.
    "org/mmr_requests/permissions.py": "A",
    "org/mmr_requests/summary.py": "H",  # Retained request history; access guarded separately.
    "org/mmr_requests/views.py": "A",  # New requests and staff sets need an active target.
    "org/models.py": "H",  # Unfiltered manager intentionally preserves FK history.
    "org/permissions.py": "A",
    "org/promotion/recipients.py": "A",
    "org/restrictions/services.py": "H",  # Locks the given row by pk; history stays with it.
    "org/restrictions/views.py": "H",  # Staff manage a departed member's history; it applies again on return.
    "org/serializers.py": "H",  # Serialize both current and historical OrgUser.
    "org/standing/api.py": "H",  # Viewer's own standing history.
    "org/standing/ledger.py": "I",
    "org/user_search.py": "A",
    "org/views_admin_team.py": "A",  # Member update 404s inactive; grant paths are G.
    "org/views_features.py": "G",
    "org/views_organization.py": "A",
    "org/views_profiles.py": "A",  # Org profile reads/edits target current members.
    "org/profile_merge.py": "H",  # Account merge retains historical rows.
    "seasons/notices/recipients.py": "A",  # Departed roster members get no DM.
    "seasons/permissions.py": "A",  # Registrants must be current members.
    "seasons/services/lifecycle.py": "I",  # Counts season roster rows, not org members.
    "seasons/services/registration.py": "A",  # Roster members and approval need active rows.
    "seasons/views/teams.py": "A",  # Roster picker lists current members only.
    "tournament/management/commands/import_prod_tournament.py": "I",
    "tournament/serializers/tournament.py": "I",
    "tournament/serializers/users.py": "I",
    "tournament/services/team_leadership.py": "H",  # Captain replacement on retained roster.
    "tournament/services/team_management.py": "H",  # Row-existence checks report created metadata, not access.
    "tournament/signals.py": "I",
    "tournament/views/csv_import.py": "I",
    "user/discord_accounts.py": "H",  # Identity merge preserves history.
    "user/member_search.py": "A",
    "user/serializers.py": "H",  # Cache invalidation covers every membership.
    "user/views_account.py": "H",  # Admin view of a target's memberships.
    "user/views_profile.py": "H",  # Steam ID change refreshes every membership.
    "user/views_search.py": "A",
}

PATTERN = re.compile(
    r"OrgUser\.objects|org_memberships|Count\([\"\x27]members[\"\x27]|organization\.members|resolve_or_create_org_user"
)


class MembershipReaderAuditTests(SimpleTestCase):
    def test_membership_readers_are_classified(self) -> None:
        backend = Path(__file__).resolve().parents[2]
        matches: set[str] = set()
        for path in backend.rglob("*.py"):
            relative = path.relative_to(backend)
            if any(
                part in {"tests", "test", "migrations", "populate", "__pycache__"}
                for part in relative.parts
            ):
                continue
            if path.name.startswith("test_") or path.name == "conftest.py":
                continue
            if PATTERN.search(path.read_text()):
                matches.add(relative.as_posix())
        self.assertEqual(
            matches - AUDIT.keys(), set(), "Unclassified membership readers"
        )
        self.assertEqual(
            AUDIT.keys() - matches, set(), "Stale membership reader classifications"
        )
