"""Staff roster service: pipeline, invariant, audit rows and the first four actions."""

from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from draft.models import (
    Draft,
    DraftEvent,
    DraftRound,
    DraftTeam,
    HeroDraft,
    HeroDraftState,
    TeamDraftState,
)
from draft.serializers.hero import HeroDraftSerializer
from draft.serializers.team import DraftRoundSerializer
from draft.services.hero_state import herodraft_state_queryset
from events.eligibility import UNMET_LABELS, Unmet, unmet_codes
from events.models import Event
from events.signups.overrides import (
    REASON_MAX_LENGTH,
    OverrideReasonRequired,
    OverrideRequired,
)
from league.models import League, LeagueUser
from org.models import Organization, OrgSettings, OrgUser
from org.models_profiles import PlayerDotaProfile
from org.settings_constants import StaffOverridePolicy
from org.settings_service import get_org_settings
from tests.helpers.team_writes import save_team_fields
from tests.legacy_team_data import (
    legacy_deputy_is_captain,
    legacy_remove_member,
    legacy_round,
    legacy_set_captain,
    legacy_set_deputy,
)
from tests.populate.utils import ensure_org_user
from tournament.models import Game, Team, TeamLog, TeamState, Tournament
from tournament.models.team import LeadershipProblem
from tournament.models.team_log import TeamLogAction, TeamLogVia
from tournament.serializers.draft import (
    DraftRoundForDraftSerializer,
    DraftRoundSerializerSlim,
    users_remaining_pks,
)
from tournament.services import team_management
from tournament.services.team_management import (
    DEFAULT_MAX_STANDINS,
    TeamChange,
    TeamManagementError,
    _apply,
    _org_settings,
    add_standin,
    mark_dropout,
    other_team_user_ids,
    remove_standin,
    rename,
    replace_captain,
    restore_member,
    set_captain,
    set_deputy,
    standin_cap,
    sub_in,
)
from tournament.services.team_signals import TeamRosterChange, team_roster_changed
from tournament.services.team_state_recording import team_state_change
from tournament.state import tournament_state_queryset
from user.tests.test_cacheops_integration import _redis_reachable


def _problems(team: Team) -> dict[str, LeadershipProblem]:
    fresh = Team.objects.nocache().get(pk=team.pk)
    member_pks = set(fresh.members.nocache().values_list("pk", flat=True))
    return Team.leadership_problems(
        member_pks, fresh.captain_id, fresh.deputy_captain_id
    )


def _serialized_team_pk(data: dict[str, Any]) -> int | None:
    team = data["team"]
    return team["pk"] if team else None


def _round_team_pks(
    tournament: Tournament, round_pks: set[int]
) -> dict[str, dict[int, int | None]]:
    """Team pk per round via `.team` and each serializer, fresh and prefetched."""
    fresh = list(DraftRound.objects.nocache().filter(pk__in=round_pks))
    state = tournament_state_queryset(fresh=True).get(pk=tournament.pk)
    prefetched = [r for r in state.draft.draft_rounds.all() if r.pk in round_pks]
    result: dict[str, dict[int, int | None]] = {}
    for path, rounds in (("fresh", fresh), ("prefetched", prefetched)):
        result[f"{path}.team"] = {r.pk: (r.team.pk if r.team else None) for r in rounds}
        for serializer in (
            DraftRoundSerializerSlim,
            DraftRoundForDraftSerializer,
            DraftRoundSerializer,
        ):
            result[f"{path}.{serializer.__name__}"] = {
                r.pk: _serialized_team_pk(serializer(r).data) for r in rounds
            }
    return result


class TeamManagementFixture:
    def setUp(self) -> None:
        super().setUp()
        self.org = Organization.objects.create(name="Roster Org")
        self.league = League.objects.create(
            organization=self.org, name="Roster League", steam_league_id=92001
        )
        self.tournament = Tournament.objects.create(
            name="Roster Cup", date_played=timezone.now(), league=self.league
        )
        self.actor = self.make_user("roster_staff")
        self.start = timezone.now() + timedelta(days=1)
        self.event = Event.objects.create(
            organization=self.org,
            name="Roster Night",
            scheduled_at=self.start,
            ends_at=self.start + timedelta(hours=3),
            created_by=self.actor,
            tournament=self.tournament,
        )
        self.c = self.make_user("roster_c")
        self.d = self.make_user("roster_d")
        self.m1 = self.make_user("roster_m1")
        self.m2 = self.make_user("roster_m2")
        self.o1 = self.make_user("roster_o1")
        self.outsider = self.make_user("roster_outsider")
        self.tournament.users.add(self.c, self.d, self.m1, self.m2, self.o1)
        with team_state_change([]):
            self.team = Team.objects.create(
                tournament=self.tournament, name="Rostered", captain=self.c
            )
            self.team.members.add(self.c, self.d, self.m1, self.m2)
            self.team.deputy_captain = self.d
            self.team.save()
            self.other = Team.objects.create(
                tournament=self.tournament, name="Others", captain=self.o1
            )
            self.other.members.add(self.o1)
        self.mark_operation()

    def mark_operation(self) -> None:
        self.log_marker = set(TeamLog.objects.values_list("pk", flat=True))
        self.revision_marker = {
            team.pk: TeamState.objects.filter(team_identity_id=team.pk)
            .latest("revision")
            .revision
            for team in (self.team, self.other)
        }

    def set_fields(self, team: Team, **fields: Any) -> Team:
        fresh = save_team_fields(team, **fields)
        self.mark_operation()
        return fresh

    def operation_logs(self) -> Any:
        return TeamLog.objects.exclude(pk__in=self.log_marker)

    def make_user(self, username: str) -> CustomUser:
        user = CustomUser.objects.create_user(username=username, password="test")
        ensure_org_user(user, self.org, mmr=3000)
        return user

    def gate_event(self) -> CustomUser:
        Event.objects.filter(pk=self.event.pk).update(
            require_steam_id=True, min_mmr=5000
        )
        user = self.make_user("roster_low")
        profile = PlayerDotaProfile.objects.create(
            org_user=OrgUser.objects.get(user=user, organization=self.org)
        )
        profile.declare_rank("active")
        profile.mmr = 3000
        profile.save()
        return user

    def refresh(self, team: Team) -> Team:
        return Team.objects.nocache().get(pk=team.pk)

    def make_ghost_captain(self, team: Team, outsider: CustomUser) -> Team:
        assert not team.members.nocache().filter(pk=outsider.pk).exists()
        legacy_set_captain(team, outsider)
        team = self.refresh(team)
        assert _problems(team).get("captain") == LeadershipProblem.CAPTAIN_NOT_MEMBER
        return team

    def make_ghost_deputy(self, team: Team, outsider: CustomUser) -> Team:
        assert not team.members.nocache().filter(pk=outsider.pk).exists()
        legacy_set_deputy(team, outsider, require_non_member=True)
        team = self.refresh(team)
        assert (
            _problems(team).get("deputy_captain") == LeadershipProblem.DEPUTY_NOT_MEMBER
        )
        return team

    def make_deputy_is_captain(self, team: Team) -> Team:
        legacy_deputy_is_captain(team)
        team = self.refresh(team)
        assert (
            _problems(team).get("deputy_captain") == LeadershipProblem.DEPUTY_IS_CAPTAIN
        )
        return team

    def drop_member_silently(self, team: Team, user: CustomUser) -> Team:
        legacy_remove_member(team, user)
        team = self.refresh(team)
        if user.pk in (team.captain_id, team.deputy_captain_id):
            assert _problems(team)
        return team

    def only_log(self) -> TeamLog:
        rows = list(self.operation_logs().filter(team_snapshot_id=self.team.pk))
        self.assertEqual(len(rows), 1)
        return rows[0]

    def member_pks(self, team: Team) -> set[int]:
        return set(self.refresh(team).members.nocache().values_list("pk", flat=True))


class FixtureHelperTests(TeamManagementFixture, TestCase):
    def test_helpers_produce_problems(self) -> None:
        team = self.make_deputy_is_captain(self.team)
        self.assertEqual(team.deputy_captain_id, self.c.pk)
        team = self.set_fields(team, deputy_captain=None)
        team = self.make_ghost_captain(team, self.outsider)
        team = self.make_ghost_deputy(team, self.o1)
        self.assertEqual(
            _problems(team),
            {
                "captain": LeadershipProblem.CAPTAIN_NOT_MEMBER,
                "deputy_captain": LeadershipProblem.DEPUTY_NOT_MEMBER,
            },
        )
        self.assertEqual(self.operation_logs().count(), 0)

    def test_drop_member_silently_skips_succession(self) -> None:
        team = self.drop_member_silently(self.team, self.c)
        self.assertEqual(team.captain_id, self.c.pk)
        self.assertEqual(
            _problems(team)["captain"], LeadershipProblem.CAPTAIN_NOT_MEMBER
        )


class RenameTests(TeamManagementFixture, TestCase):
    def test_rename_writes_one_log(self) -> None:
        change = rename(
            self.team,
            "  Renamed  ",
            actor=self.actor,
            via=TeamLogVia.WEB,
            reason="typo",
        )
        self.assertIsInstance(change, TeamChange)
        self.assertEqual(change.overridden, [])
        self.assertEqual(self.refresh(self.team).name, "Renamed")
        row = self.only_log()
        self.assertEqual(row.pk, change.log.pk)
        self.assertEqual(row.action, TeamLogAction.RENAME)
        self.assertEqual(row.via, TeamLogVia.WEB)
        self.assertEqual(row.actor_id, self.actor.pk)
        self.assertEqual(row.reason, "typo")
        self.assertEqual(row.team_id, self.team.pk)
        self.assertEqual(row.tournament_id, self.tournament.pk)
        self.assertEqual(row.event_id, self.event.pk)
        self.assertEqual(row.organization_id, self.org.pk)
        self.assertEqual(row.occasion_at, self.event.ends_at)
        self.assertEqual(row.team_name, "Renamed")
        self.assertEqual(row.details["before"]["name"], "Rostered")
        self.assertEqual(row.details["after"]["name"], "Renamed")
        self.assertEqual(
            row.details["after"]["member_ids"],
            sorted([self.c.pk, self.d.pk, self.m1.pk, self.m2.pk]),
        )

    def test_rename_needs_no_reason(self) -> None:
        rename(self.team, "New", actor=self.actor, via=TeamLogVia.WEB)
        self.assertEqual(self.refresh(self.team).name, "New")
        self.assertEqual(self.only_log().reason, "")

    def test_reason_over_limit_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            set_deputy(
                self.team,
                self.m1,
                actor=self.actor,
                via=TeamLogVia.WEB,
                reason="r" * (REASON_MAX_LENGTH + 1),
            )
        self.assertEqual(ctx.exception.code, "reason_too_long")
        self.assertEqual(self.refresh(self.team).deputy_captain_id, self.d.pk)
        set_deputy(
            self.team,
            self.m1,
            actor=self.actor,
            via=TeamLogVia.WEB,
            reason="r" * REASON_MAX_LENGTH,
        )

    def test_rename_blank_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            rename(self.team, "   ", actor=self.actor, via=TeamLogVia.WEB, reason="x")
        self.assertEqual(ctx.exception.code, "name_blank")

    def test_rename_same_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            rename(
                self.team,
                " Rostered ",
                actor=self.actor,
                via=TeamLogVia.WEB,
                reason="x",
            )
        self.assertEqual(ctx.exception.code, "name_unchanged")

    def test_rename_256_chars_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            rename(
                self.team, "n" * 256, actor=self.actor, via=TeamLogVia.WEB, reason="x"
            )
        self.assertEqual(ctx.exception.code, "name_too_long")
        rename(self.team, "n" * 255, actor=self.actor, via=TeamLogVia.WEB, reason="x")

    def test_refusal_writes_no_log(self) -> None:
        for name in ("", "Rostered", "n" * 256):
            with self.assertRaises(TeamManagementError):
                rename(
                    self.team, name, actor=self.actor, via=TeamLogVia.WEB, reason="x"
                )
        self.assertEqual(self.operation_logs().count(), 0)

    def test_system_via_needs_no_reason(self) -> None:
        rename(self.team, "Auto", actor=None, via=TeamLogVia.SYSTEM)
        self.assertEqual(self.only_log().via, TeamLogVia.SYSTEM)

    def test_rename_on_ghost_captain_team_succeeds(self) -> None:
        team = self.make_ghost_captain(self.team, self.outsider)
        before = _problems(team)

        rename(team, "Still Ghosted", actor=self.actor, via=TeamLogVia.WEB, reason="x")

        self.assertEqual(self.refresh(team).name, "Still Ghosted")
        self.assertEqual(_problems(team), before)

    def test_org_settings_reach_check_overrides(self) -> None:
        with patch.object(
            team_management, "check_overrides", wraps=team_management.check_overrides
        ) as spy:
            rename(self.team, "Spied", actor=self.actor, via=TeamLogVia.WEB, reason="x")
        settings = spy.call_args.kwargs["org_settings"]
        self.assertIsNotNone(settings)
        self.assertEqual(settings.organization_id, self.org.pk)


class SetDeputyTests(TeamManagementFixture, TestCase):
    def test_set_deputy_member(self) -> None:
        set_deputy(self.team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r")
        self.assertEqual(self.refresh(self.team).deputy_captain_id, self.m1.pk)
        row = self.only_log()
        self.assertEqual(row.action, TeamLogAction.SET_DEPUTY)
        self.assertEqual(row.target_user_id, self.m1.pk)
        self.assertEqual(row.details["before"]["deputy_captain_id"], self.d.pk)
        self.assertEqual(row.details["after"]["deputy_captain_id"], self.m1.pk)

    def test_set_deputy_none_requires_reason(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            set_deputy(self.team, None, actor=self.actor, via=TeamLogVia.WEB)
        self.assertEqual(ctx.exception.code, "reason_required")
        self.assertEqual(self.refresh(self.team).deputy_captain_id, self.d.pk)

    def test_set_deputy_none_targets_outgoing(self) -> None:
        set_deputy(self.team, None, actor=self.actor, via=TeamLogVia.WEB, reason="r")
        self.assertIsNone(self.refresh(self.team).deputy_captain_id)
        self.assertEqual(self.only_log().target_user_id, self.d.pk)

    def test_set_deputy_none_without_deputy_refused(self) -> None:
        self.set_fields(self.team, deputy_captain=None)
        with self.assertRaises(TeamManagementError) as ctx:
            set_deputy(
                self.team, None, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
        self.assertEqual(ctx.exception.code, "no_deputy")

    def test_set_deputy_captain_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            set_deputy(
                self.team, self.c, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
        self.assertEqual(ctx.exception.code, "deputy_is_captain")

    def test_set_deputy_already_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            set_deputy(
                self.team, self.d, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
        self.assertEqual(ctx.exception.code, "already_deputy")
        self.assertIn("already", ctx.exception.message)

    def test_set_deputy_standin_refused(self) -> None:
        self.team.dropin_members.add(self.outsider)
        with self.assertRaises(TeamManagementError) as ctx:
            set_deputy(
                self.team,
                self.outsider,
                actor=self.actor,
                via=TeamLogVia.WEB,
                reason="r",
            )
        self.assertEqual(ctx.exception.code, "deputy_is_standin")
        self.assertIn("sub them in first", ctx.exception.message)

    def test_set_deputy_non_member_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            set_deputy(
                self.team,
                self.outsider,
                actor=self.actor,
                via=TeamLogVia.WEB,
                reason="r",
            )
        self.assertEqual(ctx.exception.code, "deputy_not_member")
        self.assertEqual(self.operation_logs().count(), 0)

    def test_self_action_without_reason_ok(self) -> None:
        set_deputy(self.team, None, actor=self.d, via=TeamLogVia.WEB)
        row = self.only_log()
        self.assertEqual(row.actor_id, self.d.pk)
        self.assertEqual(row.reason, "")

    def test_deputy_is_captain_fixed_by_clearing(self) -> None:
        team = self.make_deputy_is_captain(self.team)

        set_deputy(team, None, actor=self.actor, via=TeamLogVia.WEB, reason="fix")

        self.assertEqual(_problems(team), {})
        rows = list(self.operation_logs().order_by("pk"))
        self.assertEqual(
            [row.action for row in rows], ["capture_refresh", "set_deputy"]
        )
        self.assertEqual(rows[-1].target_user_id, self.c.pk)
        self.assertEqual(rows[-1].before_state_id, rows[0].after_state_id)
        self.assertEqual(rows[-1].after_state.payload["deputy_captain_id"], None)

    def test_ghost_deputy_replaced_by_member(self) -> None:
        team = self.make_ghost_deputy(self.team, self.outsider)

        set_deputy(team, self.m2, actor=self.actor, via=TeamLogVia.WEB, reason="fix")

        self.assertEqual(_problems(team), {})

    def test_set_deputy_on_ghost_captain_team(self) -> None:
        team = self.make_ghost_captain(self.team, self.outsider)

        set_deputy(team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r")

        self.assertEqual(
            _problems(team), {"captain": LeadershipProblem.CAPTAIN_NOT_MEMBER}
        )


class StandinAndRestoreTests(TeamManagementFixture, TestCase):
    def test_remove_standin(self) -> None:
        self.team.dropin_members.add(self.outsider)

        self.mark_operation()
        remove_standin(
            self.team, self.outsider, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertFalse(
            self.refresh(self.team).dropin_members.filter(pk=self.outsider.pk).exists()
        )
        row = self.only_log()
        self.assertEqual(row.action, TeamLogAction.REMOVE_STANDIN)
        self.assertEqual(row.target_user_id, self.outsider.pk)
        self.assertEqual(row.details["before"]["dropin_ids"], [self.outsider.pk])
        self.assertEqual(row.details["after"]["dropin_ids"], [])

    def test_remove_standin_not_standin_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            remove_standin(
                self.team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
        self.assertEqual(ctx.exception.code, "not_standin")
        self.assertIn(self.m1.pk, self.member_pks(self.team))

    def test_remove_standin_self_needs_no_reason(self) -> None:
        self.team.dropin_members.add(self.outsider)
        self.mark_operation()
        remove_standin(
            self.team, self.outsider, actor=self.outsider, via=TeamLogVia.WEB
        )
        self.assertEqual(self.only_log().reason, "")

    def test_restore_member(self) -> None:
        self.team.left_members.add(self.outsider)
        tournament_users = set(self.tournament.users.values_list("pk", flat=True))

        self.mark_operation()
        restore_member(
            self.team, self.outsider, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        team = self.refresh(self.team)
        self.assertIn(self.outsider.pk, self.member_pks(team))
        self.assertFalse(team.left_members.filter(pk=self.outsider.pk).exists())
        self.assertEqual(
            set(self.tournament.users.values_list("pk", flat=True)), tournament_users
        )
        row = self.only_log()
        self.assertEqual(row.action, TeamLogAction.RESTORE_MEMBER)
        self.assertEqual(row.details["before"]["left_ids"], [self.outsider.pk])
        self.assertEqual(row.details["after"]["left_ids"], [])

    def test_restore_member_on_other_team_refused(self) -> None:
        self.team.left_members.add(self.o1)
        with self.assertRaises(TeamManagementError) as ctx:
            restore_member(
                self.team, self.o1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
        self.assertEqual(ctx.exception.code, "on_other_team")
        self.assertNotIn(self.o1.pk, self.member_pks(self.team))

    def test_restore_member_standin_elsewhere_refused(self) -> None:
        self.team.left_members.add(self.outsider)
        self.other.dropin_members.add(self.outsider)
        with self.assertRaises(TeamManagementError) as ctx:
            restore_member(
                self.team,
                self.outsider,
                actor=self.actor,
                via=TeamLogVia.WEB,
                reason="r",
            )
        self.assertEqual(ctx.exception.code, "on_other_team")

    def test_restore_member_not_left_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            restore_member(
                self.team,
                self.outsider,
                actor=self.actor,
                via=TeamLogVia.WEB,
                reason="r",
            )
        self.assertEqual(ctx.exception.code, "not_dropout")

    def test_other_team_user_ids(self) -> None:
        self.other.dropin_members.add(self.outsider)
        self.team.dropin_members.add(self.m2)
        self.assertEqual(other_team_user_ids(self.team), {self.o1.pk, self.outsider.pk})

    def test_standin_cap_default(self) -> None:
        self.assertEqual(standin_cap(self.team), DEFAULT_MAX_STANDINS)
        self.assertEqual(DEFAULT_MAX_STANDINS, 2)


class InvariantTests(TeamManagementFixture, TestCase):
    def run_apply(
        self, team: Team, mutate: Any, touched: tuple[str, ...] = ()
    ) -> TeamChange:
        return _apply(
            team,
            TeamLogAction.RENAME,
            actor=self.actor,
            via=TeamLogVia.WEB,
            reason="r",
            acknowledged_codes=(),
            target_user=lambda t: None,
            affected_users=lambda t: [],
            validate=lambda t: [],
            mutate=mutate,
            touched=touched,
        )

    def test_invariant_rolls_back_new_problem(self) -> None:
        def mutate(team: Team) -> dict[str, Any]:
            team.name = "Broken"
            team.deputy_captain = team.captain
            team.save()
            return {}

        with self.assertRaises(TeamManagementError) as ctx:
            self.run_apply(self.team, mutate)
        self.assertEqual(ctx.exception.code, "leadership_invariant")
        team = self.refresh(self.team)
        self.assertEqual(team.deputy_captain_id, self.d.pk)
        self.assertEqual(team.name, "Rostered")
        self.assertEqual(self.operation_logs().count(), 0)

    def test_invariant_problem_kind_change_refused(self) -> None:
        team = self.make_ghost_deputy(self.team, self.outsider)

        def mutate(locked: Team) -> dict[str, Any]:
            locked.deputy_captain = locked.captain
            locked.save()
            return {}

        with self.assertRaises(TeamManagementError) as ctx:
            self.run_apply(team, mutate)
        self.assertEqual(ctx.exception.code, "leadership_invariant")
        self.assertEqual(self.refresh(team).deputy_captain_id, self.outsider.pk)

    def test_invariant_touched_key_must_be_clean(self) -> None:
        team = self.make_ghost_deputy(self.team, self.outsider)

        def mutate(locked: Team) -> dict[str, Any]:
            locked.name = "Touched"
            locked.save()
            return {}

        with self.assertRaises(TeamManagementError) as ctx:
            self.run_apply(team, mutate, touched=("deputy_captain",))
        self.assertEqual(ctx.exception.code, "leadership_invariant")
        self.assertEqual(self.refresh(team).name, "Rostered")

    def test_existing_problem_kept_is_allowed(self) -> None:
        team = self.make_ghost_deputy(self.team, self.outsider)

        def mutate(locked: Team) -> dict[str, Any]:
            locked.name = "Kept"
            locked.save()
            return {}

        self.run_apply(team, mutate)
        self.assertEqual(self.refresh(team).name, "Kept")


class RosterSignalTests(TeamManagementFixture, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.changes: list[TeamRosterChange] = []

        def receiver(sender: type, change: TeamRosterChange, **kwargs: Any) -> None:
            self.changes.append(change)

        self.receiver = receiver
        team_roster_changed.connect(receiver, sender=Team, weak=False)
        self.addCleanup(team_roster_changed.disconnect, receiver, sender=Team)

    def test_signal_sent_on_commit(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            change = rename(
                self.team, "Signalled", actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
            self.assertEqual(self.changes, [])
        self.assertEqual(len(self.changes), 1)
        sent = self.changes[0]
        self.assertEqual(sent.action, "rename")
        self.assertEqual(sent.log_id, change.log.pk)
        self.assertEqual(sent.team_id, self.team.pk)
        self.assertEqual(sent.event_id, self.event.pk)
        self.assertEqual(sent.before["name"], "Rostered")
        self.assertEqual(sent.after["name"], "Signalled")

    def test_refusal_sends_nothing(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            with self.assertRaises(TeamManagementError):
                rename(self.team, "", actor=self.actor, via=TeamLogVia.WEB, reason="r")
        self.assertEqual(self.changes, [])


class TeamManagementCacheTests(TeamManagementFixture, TransactionTestCase):
    def setUp(self) -> None:
        if not _redis_reachable():
            self.skipTest("Cacheops Redis not reachable")
        super().setUp()

    def test_rename_visible_through_team_view_cache(self) -> None:
        client = APIClient()
        url = f"/api/teams/{self.team.pk}/"
        self.assertEqual(client.get(url).json()["name"], "Rostered")

        rename(self.team, "Fresh", actor=self.actor, via=TeamLogVia.WEB, reason="r")

        self.assertEqual(client.get(url).json()["name"], "Fresh")


class SetCaptainTests(TeamManagementFixture, TestCase):
    def captain(self, user: CustomUser, **kwargs: Any) -> TeamChange:
        kwargs.setdefault("reason", "r")
        return set_captain(
            self.team, user, actor=self.actor, via=TeamLogVia.WEB, **kwargs
        )

    def test_set_captain_member(self) -> None:
        change = self.captain(self.m1)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.m1.pk)
        self.assertEqual(team.deputy_captain_id, self.d.pk)
        self.assertIn(self.c.pk, self.member_pks(team))
        row = self.only_log()
        self.assertEqual(row.pk, change.log.pk)
        self.assertEqual(row.action, TeamLogAction.SET_CAPTAIN)
        self.assertEqual(row.target_user_id, self.m1.pk)
        self.assertEqual(row.details["before"]["captain_id"], self.c.pk)
        self.assertEqual(row.details["after"]["captain_id"], self.m1.pk)
        self.assertEqual(row.details["draft_rounds_updated"], 0)
        self.assertTrue(row.details["presence_reset"])
        self.assertNotIn("added_to_tournament", row.details)

    def test_set_captain_requires_reason(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.captain(self.m1, reason="")
        self.assertEqual(ctx.exception.code, "reason_required")
        self.assertEqual(self.refresh(self.team).captain_id, self.c.pk)

    def test_set_captain_deputy_clears_deputy(self) -> None:
        self.captain(self.d)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.d.pk)
        self.assertIsNone(team.deputy_captain_id)
        self.assertEqual(_problems(team), {})

    def test_set_captain_standin_moves_into_members(self) -> None:
        standin = CustomUser.objects.create_user(username="roster_s", password="t")
        self.team.dropin_members.add(standin)

        self.mark_operation()
        self.captain(standin)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, standin.pk)
        self.assertIn(standin.pk, self.member_pks(team))
        self.assertIn(self.c.pk, self.member_pks(team))
        self.assertFalse(team.dropin_members.nocache().filter(pk=standin.pk).exists())
        self.assertTrue(self.tournament.users.filter(pk=standin.pk).exists())
        details = self.only_log().details
        self.assertTrue(details["added_to_tournament"])
        self.assertTrue(details["org_user_created"])
        self.assertTrue(details["league_user_created"])
        self.assertTrue(
            LeagueUser.objects.filter(user=standin, league=self.league).exists()
        )

    def test_set_captain_same_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.captain(self.c)
        self.assertEqual(ctx.exception.code, "already_captain")
        self.assertFalse(self.operation_logs().exists())

    def test_set_captain_non_member_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.captain(self.outsider)
        self.assertEqual(ctx.exception.code, "captain_not_member")
        self.assertFalse(self.operation_logs().exists())

    def test_reseat_ghost_captain(self) -> None:
        team = self.drop_member_silently(self.team, self.c)
        self.assertIn("captain", _problems(team))

        change = self.captain(self.c)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.c.pk)
        self.assertIn(self.c.pk, self.member_pks(team))
        self.assertEqual(_problems(team), {})
        self.assertNotIn("draft_rounds_updated", change.log.details)

    def test_reseat_from_left_members(self) -> None:
        self.drop_member_silently(self.team, self.c)
        self.team.left_members.add(self.c)

        self.captain(self.c)

        team = self.refresh(self.team)
        self.assertIn(self.c.pk, self.member_pks(team))
        self.assertFalse(team.left_members.nocache().filter(pk=self.c.pk).exists())

    def test_reseat_refused_when_on_other_team(self) -> None:
        self.drop_member_silently(self.team, self.c)
        self.other.members.add(self.c)

        with self.assertRaises(TeamManagementError) as ctx:
            self.captain(self.c)
        self.assertEqual(ctx.exception.code, "on_other_team")
        self.assertNotIn(self.c.pk, self.member_pks(self.team))

    def test_repair_ghost_captain_and_deputy_stepwise(self) -> None:
        team = self.make_ghost_captain(self.team, self.outsider)
        team = self.make_ghost_deputy(team, self.o1)
        self.assertEqual(set(_problems(team)), {"captain", "deputy_captain"})

        set_deputy(team, None, actor=self.actor, via=TeamLogVia.WEB, reason="r")
        self.assertEqual(set(_problems(self.team)), {"captain"})
        self.captain(self.m1)

        self.assertEqual(_problems(self.team), {})
        self.assertEqual(self.refresh(self.team).captain_id, self.m1.pk)


class CaptainDraftFollowUpTests(TeamManagementFixture, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.p1 = self.make_user("roster_p1")
        self.p2 = self.make_user("roster_p2")
        self.tournament.users.add(self.p1, self.p2)

    def make_draft(self, state: str, style: str = "snake") -> Draft:
        return Draft.objects.create(
            tournament=self.tournament, state=state, draft_style=style
        )

    def captain(self, user: CustomUser) -> TeamChange:
        return set_captain(
            self.team, user, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

    def make_herodraft(self, state: str = HeroDraftState.DRAFTING) -> HeroDraft:
        game = Game.objects.create(tournament=self.tournament)
        herodraft = HeroDraft.objects.create(game=game, state=state)
        DraftTeam.objects.create(draft=herodraft, tournament_team=self.team)
        DraftTeam.objects.create(draft=herodraft, tournament_team=self.other)
        return herodraft

    def test_team_rounds_follow(self) -> None:
        draft = self.make_draft(TeamDraftState.DRAFTING)
        picked = legacy_round(
            draft=draft, captain=self.c, pick_number=1, choice=self.p1
        )
        open_a = DraftRound.objects.create(draft=draft, captain=self.c, pick_number=3)
        open_b = DraftRound.objects.create(draft=draft, captain=self.c, pick_number=5)
        other = DraftRound.objects.create(draft=draft, captain=self.o1, pick_number=2)

        change = self.captain(self.m1)

        captains = dict(DraftRound.objects.nocache().values_list("pk", "captain_id"))
        self.assertEqual(captains[picked.pk], self.m1.pk)
        self.assertEqual(captains[open_a.pk], self.m1.pk)
        self.assertEqual(captains[open_b.pk], self.m1.pk)
        self.assertEqual(captains[other.pk], self.o1.pk)
        self.assertEqual(change.log.details["draft_rounds_updated"], 3)
        self.assertEqual(change.log.details["draft_picked_rounds_updated"], 1)

    def test_picked_rounds_keep_their_team(self) -> None:
        draft = self.make_draft(TeamDraftState.DRAFTING)
        picked = legacy_round(
            draft=draft, captain=self.c, pick_number=1, choice=self.p1
        )

        self.captain(self.m1)

        fresh = DraftRound.objects.nocache().get(pk=picked.pk)
        self.assertEqual(fresh.team, self.team)

    def test_undo_old_captain_pick_after_captain_change(self) -> None:
        draft = self.make_draft(TeamDraftState.DRAFTING)
        legacy_round(draft=draft, captain=self.o1, pick_number=1, choice=self.p2)
        last = legacy_round(draft=draft, captain=self.c, pick_number=2, choice=self.p1)
        self.other.members.add(self.p2)
        self.team.members.add(self.p1)
        self.captain(self.m1)
        staff = CustomUser.objects.create_superuser(
            username="roster_admin", password="test"
        )
        client = APIClient()
        client.force_authenticate(staff)

        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(
                "/api/tournaments/undo-pick", {"draft_pk": draft.pk}, format="json"
            )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotIn(self.p1.pk, self.member_pks(self.team))
        fresh = DraftRound.objects.nocache().get(pk=last.pk)
        self.assertIsNone(fresh.choice_id)
        self.assertEqual(fresh.captain_id, self.m1.pk)
        self.assertEqual(fresh.team, self.team)
        event = DraftEvent.objects.get(draft=draft, event_type="pick_undone")
        self.assertEqual(event.payload["team_id"], self.team.pk)
        remaining = Draft.objects.nocache().get(pk=draft.pk).users_remaining
        self.assertIn(self.p1.pk, set(remaining.values_list("pk", flat=True)))

    def test_shuffle_null_rounds_untouched(self) -> None:
        draft = self.make_draft(TeamDraftState.DRAFTING, style="shuffle")
        null_rounds = [
            DraftRound.objects.create(draft=draft, captain=None, pick_number=n)
            for n in (1, 2, 3)
        ]
        self.set_fields(self.team, captain=None)

        change = self.captain(self.m1)

        self.assertEqual(
            set(
                DraftRound.objects.nocache()
                .filter(pk__in=[r.pk for r in null_rounds])
                .values_list("captain_id", flat=True)
            ),
            {None},
        )
        self.assertEqual(change.log.details["draft_rounds_updated"], 0)
        self.assertEqual(
            change.log.details["draft_rounds_skipped_reason"], "no_previous_captain"
        )

    def test_old_captain_not_in_pool(self) -> None:
        draft = self.make_draft(TeamDraftState.DRAFTING)
        DraftRound.objects.create(draft=draft, captain=self.c, pick_number=1)

        self.captain(self.m1)

        fresh = Draft.objects.nocache().get(pk=draft.pk)
        remaining = set(fresh.users_remaining.values_list("pk", flat=True))
        self.assertNotIn(self.c.pk, remaining)
        self.assertEqual(remaining, {self.p1.pk, self.p2.pk})
        state = tournament_state_queryset(fresh=True).get(pk=self.tournament.pk)
        pool = users_remaining_pks(state.draft)
        self.assertNotIn(self.c.pk, pool)
        self.assertEqual(set(pool), {self.p1.pk, self.p2.pk})

    def test_standin_not_in_pool(self) -> None:
        draft = self.make_draft(TeamDraftState.DRAFTING)
        DraftRound.objects.create(draft=draft, captain=self.c, pick_number=1)

        add_standin(self.team, self.p1, actor=None, via=TeamLogVia.WEB, reason="r")

        fresh = Draft.objects.nocache().get(pk=draft.pk)
        remaining = set(fresh.users_remaining.values_list("pk", flat=True))
        self.assertEqual(remaining, {self.p2.pk})
        state = tournament_state_queryset(fresh=True).get(pk=self.tournament.pk)
        self.assertEqual(set(users_remaining_pks(state.draft)), {self.p2.pk})

    def test_presence_reset_and_pending_emits(self) -> None:
        draft = self.make_draft(TeamDraftState.PENDING)
        Team.objects.filter(pk=self.team.pk).update(
            draft_is_ready=True, draft_is_connected=True, draft_has_connected=True
        )

        self.captain(self.m1)

        team = self.refresh(self.team)
        self.assertFalse(team.draft_is_ready)
        self.assertFalse(team.draft_is_connected)
        self.assertFalse(team.draft_has_connected)
        event = DraftEvent.objects.get(draft=draft, event_type="team_changed")
        self.assertEqual(
            event.payload,
            {"team_id": self.team.pk, "team_name": "Rostered", "pick_number": None},
        )
        self.assertEqual(event.actor_id, self.actor.pk)

    def test_completed_draft_emits_nothing(self) -> None:
        draft = self.make_draft(TeamDraftState.COMPLETED)

        self.captain(self.m1)

        self.assertFalse(DraftEvent.objects.filter(draft=draft).exists())

    def test_waiting_herodraft_ready_reset(self) -> None:
        herodraft = self.make_herodraft(HeroDraftState.WAITING_FOR_CAPTAINS)
        DraftTeam.objects.filter(draft=herodraft).update(
            is_ready=True, is_connected=True
        )

        with patch.object(team_management, "broadcast_herodraft_state"):
            with self.captureOnCommitCallbacks(execute=True):
                self.captain(self.m1)

        flags = {
            dt.tournament_team_id: (dt.is_ready, dt.is_connected)
            for dt in DraftTeam.objects.nocache().filter(draft=herodraft)
        }
        self.assertEqual(flags[self.team.pk], (False, False))
        self.assertEqual(flags[self.other.pk], (True, True))
        self.assertEqual(
            HeroDraft.objects.nocache().get(pk=herodraft.pk).state,
            HeroDraftState.WAITING_FOR_CAPTAINS,
        )

    def test_drafting_herodraft_keeps_connected(self) -> None:
        herodraft = self.make_herodraft(HeroDraftState.DRAFTING)
        DraftTeam.objects.filter(draft=herodraft).update(
            is_ready=True, is_connected=True
        )

        with patch.object(team_management, "broadcast_herodraft_state"):
            with self.captureOnCommitCallbacks(execute=True):
                self.captain(self.m1)

        own = DraftTeam.objects.nocache().get(
            draft=herodraft, tournament_team=self.team
        )
        self.assertTrue(own.is_connected)

    def test_live_herodrafts_broadcast_each(self) -> None:
        first = self.make_herodraft()
        second = self.make_herodraft(HeroDraftState.WAITING_FOR_CAPTAINS)
        self.make_herodraft(HeroDraftState.COMPLETED)
        self.make_herodraft(HeroDraftState.ABANDONED)

        refresh = patch.object(
            team_management,
            "_refresh_herodrafts",
            wraps=team_management._refresh_herodrafts,
        )
        order: list[str] = []
        with (
            refresh as refresh_spy,
            patch.object(team_management, "broadcast_herodraft_state") as spy,
            patch.object(team_management, "invalidate_obj") as invalidate,
        ):
            spy.side_effect = lambda *a, **k: order.append("broadcast")
            invalidate.side_effect = lambda *a, **k: order.append("invalidate")
            with self.captureOnCommitCallbacks(execute=True):
                self.captain(self.m1)
                spy.assert_not_called()

        refresh_spy.assert_called_once()
        # team + 2 drafts + 4 draft teams, all before any broadcast
        self.assertEqual(order, ["invalidate"] * 7 + ["broadcast"] * 2)
        self.assertEqual(
            sorted(call.args[0].pk for call in spy.call_args_list),
            sorted([first.pk, second.pk]),
        )
        self.assertEqual(
            {call.args[1] for call in spy.call_args_list}, {"team_changed"}
        )


class HeroDraftCaptainCacheTests(TeamManagementFixture, TransactionTestCase):
    def setUp(self) -> None:
        if not _redis_reachable():
            self.skipTest("Cacheops Redis not reachable")
        super().setUp()
        game = Game.objects.create(tournament=self.tournament)
        self.herodraft = HeroDraft.objects.create(
            game=game, state=HeroDraftState.DRAFTING
        )
        DraftTeam.objects.create(draft=self.herodraft, tournament_team=self.team)

    def captain_pk(self) -> int:
        draft = herodraft_state_queryset().get(id=self.herodraft.pk)
        return HeroDraftSerializer(draft).data["draft_teams"][0]["captain"]["pk"]

    def test_herodraft_read_shows_new_captain(self) -> None:
        self.assertEqual(self.captain_pk(), self.c.pk)

        with patch.object(team_management, "broadcast_herodraft_state"):
            set_captain(
                self.team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )

        self.assertEqual(self.captain_pk(), self.m1.pk)


class DropoutTests(TeamManagementFixture, TestCase):
    def dropout(self, user: CustomUser, **kwargs: Any) -> TeamChange:
        kwargs.setdefault("reason", "r")
        return mark_dropout(
            self.team, user, actor=self.actor, via=TeamLogVia.WEB, **kwargs
        )

    def left_pks(self, team: Team) -> set[int]:
        return set(
            self.refresh(team).left_members.nocache().values_list("pk", flat=True)
        )

    def test_dropout_member(self) -> None:
        change = self.dropout(self.m1)

        team = self.refresh(self.team)
        self.assertNotIn(self.m1.pk, self.member_pks(team))
        self.assertIn(self.m1.pk, self.left_pks(team))
        self.assertEqual(team.captain_id, self.c.pk)
        self.assertEqual(team.deputy_captain_id, self.d.pk)
        self.assertTrue(self.tournament.users.filter(pk=self.m1.pk).exists())
        row = self.only_log()
        self.assertEqual(row.pk, change.log.pk)
        self.assertEqual(row.action, TeamLogAction.MARK_DROPOUT)
        self.assertEqual(row.target_user_id, self.m1.pk)
        self.assertEqual(row.details["succession"], "unchanged")
        self.assertIn(self.m1.pk, row.details["before"]["member_ids"])
        self.assertNotIn(self.m1.pk, row.details["after"]["member_ids"])

    def test_dropout_requires_reason(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.dropout(self.m1, reason="")
        self.assertEqual(ctx.exception.code, "reason_required")
        self.assertIn(self.m1.pk, self.member_pks(self.team))

    def test_self_dropout_needs_no_reason(self) -> None:
        mark_dropout(self.team, self.m1, actor=self.m1, via=TeamLogVia.WEB)
        self.assertNotIn(self.m1.pk, self.member_pks(self.team))

    def test_dropout_non_member_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.dropout(self.outsider)
        self.assertEqual(ctx.exception.code, "not_member")
        self.assertFalse(self.operation_logs().exists())

    def test_dropout_last_member_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            mark_dropout(
                self.other, self.o1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
        self.assertEqual(ctx.exception.code, "last_member")
        other = self.refresh(self.other)
        self.assertEqual(self.member_pks(other), {self.o1.pk})
        self.assertEqual(other.captain_id, self.o1.pk)
        self.assertFalse(self.operation_logs().exists())

    def test_dropout_deputy_clears_deputy(self) -> None:
        change = self.dropout(self.d)

        team = self.refresh(self.team)
        self.assertIsNone(team.deputy_captain_id)
        self.assertEqual(team.captain_id, self.c.pk)
        self.assertIn(self.d.pk, self.left_pks(team))
        self.assertEqual(change.log.details["succession"], "deputy_cleared")
        self.assertEqual(_problems(team), {})

    def test_dropout_captain_uses_deputy(self) -> None:
        draft = Draft.objects.create(
            tournament=self.tournament,
            state=TeamDraftState.DRAFTING,
            draft_style="snake",
        )
        open_round = DraftRound.objects.create(
            draft=draft, captain=self.c, pick_number=1
        )

        change = self.dropout(self.c)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.d.pk)
        self.assertIsNone(team.deputy_captain_id)
        self.assertIn(self.c.pk, self.left_pks(team))
        self.assertEqual(
            DraftRound.objects.nocache().get(pk=open_round.pk).captain_id, self.d.pk
        )
        details = change.log.details
        self.assertEqual(details["succession"], "deputy")
        self.assertEqual(details["draft_rounds_updated"], 1)
        self.assertNotIn("added_to_tournament", details)
        self.assertEqual(_problems(team), {})

    def test_dropout_captain_mmr_successor_added_to_tournament(self) -> None:
        self.set_fields(self.team, deputy_captain=None)
        high = CustomUser.objects.create_user(username="roster_high", password="t")
        ensure_org_user(high, self.org, mmr=9000)
        self.team.members.add(high)
        ensure_org_user(self.c, self.org, mmr=12000)
        self.assertFalse(self.tournament.users.filter(pk=high.pk).exists())

        change = self.dropout(self.c)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, high.pk)
        self.assertTrue(self.tournament.users.filter(pk=high.pk).exists())
        self.assertTrue(self.tournament.users.filter(pk=self.c.pk).exists())
        details = change.log.details
        self.assertEqual(details["succession"], "org_mmr")
        self.assertTrue(details["added_to_tournament"])

    def _own_directly(self) -> Organization:
        """Drop the league and hand the tournament to an org the event isn't in."""
        owner = Organization.objects.create(name="Owner Org")
        self.tournament.league = None
        self.tournament.organization = owner
        self.tournament.save()
        self.team = self.refresh(self.team)
        self.mark_operation()
        return owner

    def test_org_owned_team_promotes_by_org_mmr(self) -> None:
        owner = self._own_directly()
        self.set_fields(self.team, deputy_captain=None)
        ensure_org_user(self.d, owner, mmr=1000)
        ensure_org_user(self.m1, owner, mmr=2000)
        ensure_org_user(self.m2, owner, mmr=9000)

        change = self.dropout(self.c)

        self.assertEqual(self.refresh(self.team).captain_id, self.m2.pk)
        self.assertEqual(change.log.details["succession"], "org_mmr")

    def test_org_owned_team_uses_its_orgs_settings(self) -> None:
        owner = self._own_directly()

        settings = _org_settings(self.team)

        self.assertIsNotNone(settings)
        self.assertEqual(settings.organization_id, owner.pk)

    def test_dropout_does_not_fire_signal_rows(self) -> None:
        draft = Draft.objects.create(
            tournament=self.tournament,
            state=TeamDraftState.DRAFTING,
            draft_style="snake",
        )
        DraftRound.objects.create(draft=draft, captain=self.c, pick_number=1)
        DraftRound.objects.create(draft=draft, captain=self.c, pick_number=3)

        follow = patch.object(
            team_management,
            "follow_captain",
            wraps=team_management.follow_captain,
        )
        with follow as spy:
            change = self.dropout(self.c)

        spy.assert_called_once()
        self.assertEqual(self.operation_logs().count(), 1)
        self.assertEqual(self.only_log().pk, change.log.pk)
        self.assertEqual(change.log.details["draft_rounds_updated"], 2)
        self.assertEqual(
            DraftEvent.objects.filter(draft=draft, event_type="team_changed").count(),
            1,
        )

    def test_dropout_on_ghost_captain_team(self) -> None:
        team = self.make_ghost_captain(self.team, self.outsider)

        mark_dropout(team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r")

        self.assertEqual(
            _problems(self.team), {"captain": LeadershipProblem.CAPTAIN_NOT_MEMBER}
        )

    def test_dropout_captain_repairs_deputy_is_captain(self) -> None:
        self.make_deputy_is_captain(self.team)

        change = self.dropout(self.c)

        team = self.refresh(self.team)
        self.assertNotEqual(team.captain_id, self.c.pk)
        self.assertIn(team.captain_id, self.member_pks(team))
        self.assertIsNone(team.deputy_captain_id)
        self.assertEqual(change.log.details["succession"], "org_mmr")
        self.assertEqual(_problems(team), {})


class SubInTests(TeamManagementFixture, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.standin = self.make_user("roster_standin")
        self.team.dropin_members.add(self.standin)
        self.mark_operation()

    def sub(
        self, standin: CustomUser, replacing: CustomUser | None = None, **kwargs: Any
    ) -> TeamChange:
        kwargs.setdefault("reason", "r")
        return sub_in(
            self.team,
            standin,
            replacing,
            actor=self.actor,
            via=TeamLogVia.WEB,
            **kwargs,
        )

    def test_sub_in_grows_roster(self) -> None:
        change = self.sub(self.standin)

        team = self.refresh(self.team)
        self.assertEqual(
            self.member_pks(team),
            {self.c.pk, self.d.pk, self.m1.pk, self.m2.pk, self.standin.pk},
        )
        self.assertFalse(
            team.dropin_members.nocache().filter(pk=self.standin.pk).exists()
        )
        row = self.only_log()
        self.assertEqual(row.pk, change.log.pk)
        self.assertEqual(row.action, TeamLogAction.SUB_IN)
        self.assertEqual(row.target_user_id, self.standin.pk)
        self.assertIsNone(row.details["replacing_user_id"])
        self.assertNotIn("succession", row.details)

    def test_sub_in_replacing_member(self) -> None:
        change = self.sub(self.standin, self.m1)

        team = self.refresh(self.team)
        self.assertIn(self.standin.pk, self.member_pks(team))
        self.assertNotIn(self.m1.pk, self.member_pks(team))
        self.assertTrue(team.left_members.nocache().filter(pk=self.m1.pk).exists())
        details = self.only_log().details
        self.assertEqual(details["replacing_user_id"], self.m1.pk)
        self.assertEqual(details["succession"], "unchanged")
        self.assertEqual(change.log.target_user_id, self.standin.pk)

    def test_sub_in_replacing_captain(self) -> None:
        draft = Draft.objects.create(
            tournament=self.tournament,
            state=TeamDraftState.DRAFTING,
            draft_style="snake",
        )
        open_round = DraftRound.objects.create(
            draft=draft, captain=self.c, pick_number=1
        )

        change = self.sub(self.standin, self.c)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.d.pk)
        self.assertIsNone(team.deputy_captain_id)
        self.assertIn(self.standin.pk, self.member_pks(team))
        self.assertTrue(team.left_members.nocache().filter(pk=self.c.pk).exists())
        self.assertEqual(
            DraftRound.objects.nocache().get(pk=open_round.pk).captain_id, self.d.pk
        )
        details = change.log.details
        self.assertEqual(details["succession"], "deputy")
        self.assertEqual(details["replacing_user_id"], self.c.pk)
        self.assertEqual(self.operation_logs().count(), 1)
        self.assertEqual(_problems(team), {})

    def test_sub_in_replacing_last_member(self) -> None:
        self.other.dropin_members.add(self.outsider)

        sub_in(
            self.other,
            self.outsider,
            self.o1,
            actor=self.actor,
            via=TeamLogVia.WEB,
            reason="r",
        )

        other = self.refresh(self.other)
        self.assertEqual(self.member_pks(other), {self.outsider.pk})
        self.assertEqual(other.captain_id, self.outsider.pk)
        self.assertTrue(self.tournament.users.filter(pk=self.outsider.pk).exists())

    def test_sub_in_non_standin_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.sub(self.outsider)
        self.assertEqual(ctx.exception.code, "not_standin")
        self.assertIn("add them as a stand-in first", ctx.exception.message)
        self.assertFalse(self.operation_logs().exists())

    def test_sub_in_replacing_non_member_refused(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.sub(self.standin, self.outsider)
        self.assertEqual(ctx.exception.code, "replacing_not_member")
        team = self.refresh(self.team)
        self.assertTrue(
            team.dropin_members.nocache().filter(pk=self.standin.pk).exists()
        )
        self.assertFalse(self.operation_logs().exists())

    def test_sub_in_reason_covers_replaced_player(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            sub_in(
                self.team,
                self.standin,
                self.m1,
                actor=self.standin,
                via=TeamLogVia.WEB,
            )
        self.assertEqual(ctx.exception.code, "reason_required")


class AddStandinTests(TeamManagementFixture, TestCase):
    def add(self, user: CustomUser, **kwargs: Any) -> TeamChange:
        kwargs.setdefault("reason", "r")
        return add_standin(
            self.team, user, actor=self.actor, via=TeamLogVia.WEB, **kwargs
        )

    def fill_standins(self) -> None:
        for i in range(DEFAULT_MAX_STANDINS):
            self.team.dropin_members.add(self.make_user(f"roster_s{i}"))
        self.mark_operation()

    def test_add_standin(self) -> None:
        change = self.add(self.outsider)

        team = self.refresh(self.team)
        self.assertTrue(team.dropin_members.filter(pk=self.outsider.pk).exists())
        self.assertNotIn(self.outsider.pk, self.member_pks(team))
        self.assertFalse(self.tournament.users.filter(pk=self.outsider.pk).exists())
        row = self.only_log()
        self.assertEqual(change.log, row)
        self.assertEqual(change.overridden, [])
        self.assertEqual(row.action, TeamLogAction.ADD_STANDIN)
        self.assertEqual(row.target_user_id, self.outsider.pk)
        self.assertEqual(row.override_rules, [])
        self.assertNotIn("violations", row.details)
        self.assertEqual(row.details["before"]["dropin_ids"], [])
        self.assertEqual(row.details["after"]["dropin_ids"], [self.outsider.pk])

    def test_add_standin_already_on_team_refused(self) -> None:
        self.team.dropin_members.add(self.o1)
        self.team.left_members.add(self.outsider)
        legacy_remove_member(self.other, self.o1)
        self.mark_operation()
        for user in (self.m1, self.o1, self.outsider):
            with self.subTest(user=user.username):
                with self.assertRaises(TeamManagementError) as ctx:
                    self.add(user)
                self.assertEqual(ctx.exception.code, "already_on_team")
        self.assertFalse(self.operation_logs().exists())

    def test_add_standin_on_other_team_refused(self) -> None:
        self.other.dropin_members.add(self.outsider)
        for user in (self.o1, self.outsider):
            with self.subTest(user=user.username):
                with self.assertRaises(TeamManagementError) as ctx:
                    self.add(user)
                self.assertEqual(ctx.exception.code, "on_other_team")
        self.assertFalse(self.refresh(self.team).dropin_members.nocache().exists())

    def test_add_standin_self_needs_no_reason(self) -> None:
        add_standin(self.team, self.outsider, actor=self.outsider, via=TeamLogVia.WEB)
        self.assertEqual(self.only_log().reason, "")

    def test_add_standin_reason_required(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.add(self.outsider, reason="")
        self.assertEqual(ctx.exception.code, "reason_required")

    def test_third_standin_requires_override(self) -> None:
        self.fill_standins()
        with self.assertRaises(OverrideRequired) as ctx:
            self.add(self.outsider)
        violations = ctx.exception.violations
        self.assertEqual([v.code for v in violations], ["team_standin_cap"])
        self.assertEqual(violations[0].category, "team")
        self.assertEqual(violations[0].rule, "override-warning")
        self.assertIn(str(DEFAULT_MAX_STANDINS), violations[0].message)
        team = self.refresh(self.team)
        self.assertEqual(team.dropin_members.count(), DEFAULT_MAX_STANDINS)
        self.assertFalse(self.operation_logs().exists())

    def test_cap_comes_from_standin_cap(self) -> None:
        with patch.object(team_management, "standin_cap", return_value=0):
            with self.assertRaises(OverrideRequired) as ctx:
                self.add(self.outsider)
        self.assertEqual(
            [v.code for v in ctx.exception.violations], ["team_standin_cap"]
        )

    def test_override_acknowledged_with_reason(self) -> None:
        self.fill_standins()

        change = self.add(
            self.outsider,
            reason="league allows a third tonight",
            acknowledged_codes=["team_standin_cap"],
        )

        self.assertEqual(change.overridden, ["team_standin_cap"])
        team = self.refresh(self.team)
        self.assertEqual(team.dropin_members.count(), DEFAULT_MAX_STANDINS + 1)
        row = self.only_log()
        self.assertEqual(row.override_rules, ["team_standin_cap"])
        self.assertEqual(row.reason, "league allows a third tonight")
        self.assertEqual(
            [v["code"] for v in row.details["violations"]], ["team_standin_cap"]
        )
        self.assertEqual(row.details["violations"][0]["category"], "team")

    def test_override_without_reason(self) -> None:
        self.fill_standins()
        with self.assertRaises(OverrideReasonRequired):
            add_standin(
                self.team,
                self.outsider,
                actor=self.outsider,
                via=TeamLogVia.WEB,
                acknowledged_codes=["team_standin_cap"],
            )
        self.assertEqual(
            self.refresh(self.team).dropin_members.count(), DEFAULT_MAX_STANDINS
        )
        self.assertFalse(self.operation_logs().exists())

    def test_silent_policy_still_raises(self) -> None:
        settings = get_org_settings(self.org)
        OrgSettings.objects.filter(pk=settings.pk).update(
            staff_override_policy=StaffOverridePolicy.SILENT
        )
        self.fill_standins()

        with patch.object(
            team_management, "check_overrides", wraps=team_management.check_overrides
        ) as spy:
            with self.assertRaises(OverrideRequired):
                self.add(self.outsider)

        passed = spy.call_args.kwargs["org_settings"]
        self.assertIsInstance(passed, OrgSettings)
        self.assertEqual(passed.pk, settings.pk)
        self.assertEqual(passed.staff_override_policy, StaffOverridePolicy.SILENT)

    def test_eligibility_violations_from_source_event(self) -> None:
        user = self.gate_event()
        event = Event.objects.get(pk=self.event.pk)
        expected = unmet_codes(event, user)
        self.assertIn("below_min_mmr", expected)
        self.assertIn("steam_id_missing", expected)

        with self.assertRaises(OverrideRequired) as ctx:
            self.add(user)

        violations = ctx.exception.violations
        self.assertCountEqual([v.code for v in violations], expected)
        for v in violations:
            self.assertEqual(v.category, "eligibility")
            self.assertEqual(v.rule, "staff-override")
            self.assertEqual(v.message, UNMET_LABELS[Unmet(v.code)])
        self.assertFalse(self.operation_logs().exists())

    def test_eligibility_override_recorded(self) -> None:
        user = self.gate_event()
        codes = unmet_codes(Event.objects.get(pk=self.event.pk), user)

        change = self.add(user, reason="verified by staff", acknowledged_codes=codes)

        self.assertCountEqual(change.overridden, codes)
        row = self.only_log()
        self.assertCountEqual(row.override_rules, codes)
        self.assertCountEqual([v["code"] for v in row.details["violations"]], codes)

    def test_no_source_event_no_eligibility_check(self) -> None:
        user = self.gate_event()
        Event.objects.filter(pk=self.event.pk).update(tournament=None)

        change = self.add(user)

        self.assertEqual(change.overridden, [])
        self.assertTrue(
            self.refresh(self.team).dropin_members.filter(pk=user.pk).exists()
        )

    def test_standin_cap_default(self) -> None:
        Event.objects.filter(pk=self.event.pk).update(tournament=None)
        self.assertEqual(standin_cap(self.team), DEFAULT_MAX_STANDINS)
        self.fill_standins()
        with self.assertRaises(OverrideRequired) as ctx:
            self.add(self.outsider)
        self.assertEqual(
            [v.code for v in ctx.exception.violations], ["team_standin_cap"]
        )


class DraftBookkeepingTests(TeamManagementFixture, TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.p1 = self.make_user("roster_p1")
        self.p2 = self.make_user("roster_p2")
        self.tournament.users.add(self.p1, self.p2)
        self.draft = Draft.objects.create(
            tournament=self.tournament,
            state=TeamDraftState.DRAFTING,
            draft_style="snake",
        )
        staff = CustomUser.objects.create_superuser(
            username="roster_admin", password="test"
        )
        self.client = APIClient()
        self.client.force_authenticate(staff)

    def pick(self, captain: CustomUser, player: CustomUser, number: int) -> DraftRound:
        draft_round = legacy_round(
            draft=self.draft, captain=captain, pick_number=number, choice=player
        )
        Team.objects.get(captain=captain, tournament=self.tournament).members.add(
            player
        )
        return draft_round

    def undo(self) -> Any:
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                "/api/tournaments/undo-pick", {"draft_pk": self.draft.pk}, format="json"
            )

    def pool(self) -> set[int]:
        fresh = Draft.objects.nocache().get(pk=self.draft.pk)
        remaining = set(fresh.users_remaining.values_list("pk", flat=True))
        state = tournament_state_queryset(fresh=True).get(pk=self.tournament.pk)
        self.assertEqual(set(users_remaining_pks(state.draft)), remaining)
        return remaining

    def test_dropout_not_in_pool(self) -> None:
        DraftRound.objects.create(draft=self.draft, captain=self.c, pick_number=1)

        mark_dropout(
            self.team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertNotIn(self.m1.pk, self.pool())

    def test_dropped_out_captain_not_in_pool(self) -> None:
        DraftRound.objects.create(draft=self.draft, captain=self.c, pick_number=1)

        mark_dropout(
            self.team, self.c, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertNotIn(self.c.pk, self.pool())

    def test_undo_pick_of_new_captain_refused(self) -> None:
        last = self.pick(self.c, self.p1, 1)
        set_captain(
            self.team, self.p1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        response = self.undo()

        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "pick_is_captain")
        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.p1.pk)
        self.assertIn(self.p1.pk, self.member_pks(team))
        self.assertEqual(
            DraftRound.objects.nocache().get(pk=last.pk).choice_id, self.p1.pk
        )
        self.assertFalse(
            TeamLog.objects.filter(action=TeamLogAction.SYSTEM_SUCCESSION).exists()
        )

    def test_undo_pick_of_dropout_clears_dropout(self) -> None:
        last = self.pick(self.c, self.p1, 1)
        mark_dropout(
            self.team, self.p1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )
        self.assertNotIn(self.p1.pk, self.pool())

        response = self.undo()

        self.assertEqual(response.status_code, 200, response.content)
        team = self.refresh(self.team)
        self.assertFalse(team.left_members.nocache().filter(pk=self.p1.pk).exists())
        self.assertIsNone(DraftRound.objects.nocache().get(pk=last.pk).choice_id)
        self.assertIn(self.p1.pk, self.pool())

    def test_undo_pick_of_deputy_clears_deputy(self) -> None:
        self.pick(self.c, self.p1, 1)
        set_deputy(self.team, self.p1, actor=self.actor, via=TeamLogVia.WEB, reason="r")
        self.mark_operation()

        response = self.undo()

        self.assertEqual(response.status_code, 200, response.content)
        team = self.refresh(self.team)
        self.assertNotIn(self.p1.pk, self.member_pks(team))
        self.assertIsNone(team.deputy_captain_id)
        self.assertEqual(team.captain_id, self.c.pk)
        self.assertEqual(_problems(team), {})
        self.assertEqual(self.only_log().action, TeamLogAction.SYSTEM_SUCCESSION)
        latest = TeamState.objects.filter(team_identity_id=self.team.pk).latest(
            "revision"
        )
        self.assertEqual(latest.revision, self.revision_marker[self.team.pk] + 1)
        self.assertIsNone(latest.payload["deputy_captain_id"])

    def test_rounds_stay_when_old_captain_leads_another_team(self) -> None:
        legacy_set_captain(self.other, self.c)
        draft_round = DraftRound.objects.create(
            draft=self.draft, captain=self.c, pick_number=1
        )

        change = set_captain(
            self.team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertEqual(
            DraftRound.objects.nocache().get(pk=draft_round.pk).captain_id, self.c.pk
        )
        self.assertEqual(change.log.details["draft_rounds_updated"], 0)
        self.assertEqual(
            change.log.details["draft_rounds_skipped_reason"],
            "old_captain_leads_other_team",
        )

    def test_rounds_keep_team_when_old_captain_leads_another_team(self) -> None:
        self.set_fields(self.team, draft_order=1)
        self.set_fields(self.other, draft_order=2)
        self.draft.build_rounds()
        own = set(
            DraftRound.objects.nocache()
            .filter(draft=self.draft, captain=self.c)
            .values_list("pk", flat=True)
        )
        self.assertEqual(len(own), 4)
        legacy_set_captain(self.other, self.c)

        change = set_captain(
            self.team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertEqual(
            change.log.details["draft_rounds_skipped_reason"],
            "old_captain_leads_other_team",
        )
        expected = dict.fromkeys(own, self.team.pk)
        for path, team_pks in _round_team_pks(self.tournament, own).items():
            with self.subTest(path=path):
                self.assertEqual(team_pks, expected)

    def test_follow_captain_moves_other_teams_rounds_baseline(self) -> None:
        self.set_fields(self.team, draft_order=1)
        self.set_fields(self.other, draft_order=2)
        self.draft.build_rounds()
        others = set(
            DraftRound.objects.nocache()
            .filter(draft=self.draft, captain=self.o1)
            .values_list("pk", flat=True)
        )
        self.assertEqual(len(others), 4)
        z = self.make_user("roster_z")
        self.tournament.users.add(z)
        self.other.members.add(z)
        self.team.members.add(self.o1)
        self.set_fields(self.team, captain=self.o1)

        first = set_captain(
            self.other, z, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )
        second = set_captain(
            self.refresh(self.team),
            self.m1,
            actor=self.actor,
            via=TeamLogVia.WEB,
            reason="r",
        )

        self.assertEqual(
            first.log.details["draft_rounds_skipped_reason"],
            "old_captain_leads_other_team",
        )
        self.assertEqual(second.log.details["draft_rounds_updated"], 4)
        for draft_round in DraftRound.objects.nocache().filter(pk__in=others):
            with self.subTest(round=draft_round.pk):
                # follow-up: narrow follow_captain to drafting_team
                self.assertEqual(draft_round.captain_id, self.m1.pk)
                self.assertEqual(draft_round.team.pk, self.other.pk)

    def test_rebuild_with_rounds_refused_after_staff_changes(self) -> None:
        self.pick(self.c, self.p1, 1)
        add_standin(
            self.team, self.p2, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        response = self.client.post(
            "/api/tournaments/draft-rebuild",
            {"tournament_pk": self.tournament.pk},
            format="json",
        )

        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "team_changes_logged")
        team = self.refresh(self.team)
        self.assertTrue(team.dropin_members.nocache().filter(pk=self.p2.pk).exists())
        self.assertIn(self.m1.pk, self.member_pks(team))

    def test_rebuild_skips_dropped_out_picks(self) -> None:
        self.pick(self.c, self.p1, 1)
        self.team.members.remove(self.p1)
        self.team.left_members.add(self.p1)

        self.draft.rebuild_teams()

        self.assertNotIn(self.p1.pk, self.member_pks(self.team))


class ReseatGhostDeputyTests(TeamManagementFixture, TestCase):
    def test_reseat_ghost_captain_who_is_also_deputy(self) -> None:
        team = self.drop_member_silently(self.team, self.c)
        legacy_set_deputy(team, self.c, require_non_member=True)

        change = set_captain(
            self.team, self.c, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.c.pk)
        self.assertIsNone(team.deputy_captain_id)
        self.assertIn(self.c.pk, self.member_pks(team))
        self.assertEqual(_problems(team), {})
        self.assertIsNone(change.log.details["after"]["deputy_captain_id"])


class SubInTournamentUserTests(TeamManagementFixture, TestCase):
    def test_sub_in_adds_standin_to_tournament(self) -> None:
        standin = self.make_user("roster_sub")
        self.team.dropin_members.add(standin)

        change = sub_in(
            self.team, standin, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertTrue(self.tournament.users.filter(pk=standin.pk).exists())
        self.assertTrue(change.log.details["added_to_tournament"])
        self.assertTrue(
            LeagueUser.objects.filter(user=standin, league=self.league).exists()
        )
        self.assertTrue(change.log.details["league_user_created"])
        self.assertFalse(change.log.details["org_user_created"])

    def test_sub_in_existing_tournament_user_not_flagged(self) -> None:
        standin = self.make_user("roster_sub2")
        self.tournament.users.add(standin)
        self.team.dropin_members.add(standin)

        change = sub_in(
            self.team, standin, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertNotIn("added_to_tournament", change.log.details)


class TournamentCacheTests(TeamManagementFixture, TransactionTestCase):
    def setUp(self) -> None:
        if not _redis_reachable():
            self.skipTest("Cacheops Redis not reachable")
        super().setUp()

    def roster(self, client: APIClient) -> dict[str, Any]:
        data = client.get(f"/api/tournaments/{self.tournament.pk}/").json()
        return next(t for t in data["teams"] if t["pk"] == self.team.pk)

    def pks(self, entries: list[Any]) -> set[int]:
        return {e["pk"] if isinstance(e, dict) else e for e in entries}

    def test_dropout_visible_through_tournament_cache(self) -> None:
        client = APIClient()
        self.assertIn(self.m1.pk, self.pks(self.roster(client)["members"]))

        mark_dropout(
            self.team, self.m1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        team = self.roster(client)
        self.assertNotIn(self.m1.pk, self.pks(team["members"]))
        self.assertIn(self.m1.pk, self.pks(team["left_members"]))

    def test_standin_visible_through_tournament_cache(self) -> None:
        client = APIClient()
        self.assertEqual(self.pks(self.roster(client)["dropin_members"]), set())

        add_standin(
            self.team, self.outsider, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

        self.assertEqual(
            self.pks(self.roster(client)["dropin_members"]), {self.outsider.pk}
        )


def eliminate(team: Team, placement: int) -> None:
    save_team_fields(team, placement=placement)


class EliminatedTeamRuleTests(TeamManagementFixture, TestCase):
    def placed_state(self) -> dict[str, Any]:
        team = self.refresh(self.other)
        return {
            "members": self.member_pks(team),
            "dropins": set(team.dropin_members.nocache().values_list("pk", flat=True)),
            "left": set(team.left_members.nocache().values_list("pk", flat=True)),
            "captain": team.captain_id,
            "deputy": team.deputy_captain_id,
            "placement": team.placement,
            "logs": TeamLog.objects.filter(team_snapshot_id=team.pk).count(),
        }

    def test_other_team_user_ids_excludes_placed_team_members_and_dropins(
        self,
    ) -> None:
        self.other.dropin_members.add(self.outsider)
        eliminate(self.other, 3)
        self.assertEqual(other_team_user_ids(self.team), set())

    def test_other_team_user_ids_still_includes_live_team(self) -> None:
        self.other.dropin_members.add(self.outsider)
        placed = Team.objects.create(tournament=self.tournament, name="Placed")
        placed.members.add(self.m2)
        eliminate(placed, 4)
        self.assertEqual(other_team_user_ids(self.team), {self.o1.pk, self.outsider.pk})

    def test_add_standin_player_of_placed_team_succeeds(self) -> None:
        eliminate(self.other, 3)
        add_standin(
            self.team, self.o1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )
        self.assertTrue(
            self.refresh(self.team)
            .dropin_members.nocache()
            .filter(pk=self.o1.pk)
            .exists()
        )

    def test_restore_member_player_of_placed_team_succeeds(self) -> None:
        self.team.left_members.add(self.o1)
        eliminate(self.other, 3)
        restore_member(
            self.team, self.o1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )
        self.assertIn(self.o1.pk, self.member_pks(self.team))

    def test_set_captain_reseat_ghost_on_placed_team_succeeds(self) -> None:
        self.drop_member_silently(self.team, self.c)
        self.other.members.add(self.c)
        eliminate(self.other, 3)
        set_captain(self.team, self.c, actor=self.actor, via=TeamLogVia.WEB, reason="r")
        self.assertIn(self.c.pk, self.member_pks(self.team))
        self.assertIn(self.c.pk, self.member_pks(self.other))

    def test_winner_team_frees_players(self) -> None:
        eliminate(self.other, 1)
        self.assertNotIn(self.o1.pk, other_team_user_ids(self.team))
        add_standin(
            self.team, self.o1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )

    def test_placed_team_rows_unchanged_after_add_standin(self) -> None:
        self.other.left_members.add(self.outsider)
        eliminate(self.other, 3)
        before = self.placed_state()
        add_standin(
            self.team, self.o1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
        )
        self.assertEqual(self.placed_state(), before)

    def test_on_other_team_detail_has_placement_hint(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            add_standin(
                self.team, self.o1, actor=self.actor, via=TeamLogVia.WEB, reason="r"
            )
        self.assertEqual(ctx.exception.code, "on_other_team")
        self.assertIn("Others", ctx.exception.message)
        self.assertIn("set its placement first", ctx.exception.message)


class ReplaceCaptainTests(TeamManagementFixture, TestCase):
    def replace(
        self, user: CustomUser, team: Team | None = None, **kwargs: Any
    ) -> TeamChange:
        kwargs.setdefault("reason", "r")
        return replace_captain(
            team or self.team, user, actor=self.actor, via=TeamLogVia.WEB, **kwargs
        )

    def left_pks(self, team: Team) -> set[int]:
        return set(
            self.refresh(team).left_members.nocache().values_list("pk", flat=True)
        )

    def dropin_pks(self, team: Team) -> set[int]:
        return set(
            self.refresh(team).dropin_members.nocache().values_list("pk", flat=True)
        )

    def team_state(self, team: Team) -> dict[str, Any]:
        fresh = self.refresh(team)
        return {
            "members": self.member_pks(fresh),
            "dropins": self.dropin_pks(fresh),
            "left": self.left_pks(fresh),
            "captain": fresh.captain_id,
            "deputy": fresh.deputy_captain_id,
            "placement": fresh.placement,
            "logs": TeamLog.objects.filter(team_snapshot_id=fresh.pk).count(),
        }

    def test_member_becomes_captain_old_captain_dropped(self) -> None:
        change = self.replace(self.m1)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.m1.pk)
        self.assertEqual(team.deputy_captain_id, self.d.pk)
        self.assertNotIn(self.c.pk, self.member_pks(team))
        self.assertIn(self.c.pk, self.left_pks(team))
        row = self.only_log()
        self.assertEqual(row.pk, change.log.pk)
        self.assertEqual(row.action, TeamLogAction.REPLACE_CAPTAIN)
        self.assertEqual(row.action, "replace_captain")
        self.assertEqual(row.target_user_id, self.m1.pk)
        self.assertEqual(row.details["before"]["captain_id"], self.c.pk)
        self.assertEqual(row.details["after"]["captain_id"], self.m1.pk)
        self.assertEqual(row.details["replacing_user_id"], self.c.pk)
        self.assertEqual(row.details["new_captain_source"], "member")
        self.assertEqual(row.details["outgoing"], "dropped")
        self.assertTrue(row.details["presence_reset"])
        self.assertEqual(_problems(team), {})

    def test_keep_outgoing_as_member(self) -> None:
        change = self.replace(self.m1, mark_outgoing_dropout=False)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.m1.pk)
        self.assertIn(self.c.pk, self.member_pks(team))
        self.assertNotIn(self.c.pk, self.left_pks(team))
        self.assertEqual(change.log.details["outgoing"], "kept")

    def test_standin_promoted_out_of_dropins(self) -> None:
        standin = self.make_user("roster_s")
        self.team.dropin_members.add(standin)

        change = self.replace(standin)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, standin.pk)
        self.assertIn(standin.pk, self.member_pks(team))
        self.assertNotIn(standin.pk, self.dropin_pks(team))
        self.assertEqual(change.log.details["new_captain_source"], "standin")

    def test_dropout_promoted_out_of_left(self) -> None:
        dropout = self.make_user("roster_left")
        self.team.left_members.add(dropout)

        change = self.replace(dropout)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, dropout.pk)
        self.assertIn(dropout.pk, self.member_pks(team))
        self.assertEqual(self.left_pks(team), {self.c.pk})
        self.assertEqual(change.log.details["new_captain_source"], "dropout")

    def test_outsider_added_to_tournament(self) -> None:
        self.assertFalse(self.tournament.users.filter(pk=self.outsider.pk).exists())

        change = self.replace(self.outsider)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.outsider.pk)
        self.assertIn(self.outsider.pk, self.member_pks(team))
        self.assertTrue(self.tournament.users.filter(pk=self.outsider.pk).exists())
        self.assertTrue(change.log.details["added_to_tournament"])
        self.assertEqual(change.log.details["new_captain_source"], "outside")

    def test_player_of_eliminated_team(self) -> None:
        eliminate(self.other, 3)
        draft = Draft.objects.create(
            tournament=self.tournament,
            state=TeamDraftState.COMPLETED,
            draft_style="snake",
        )
        o1_round = DraftRound.objects.create(
            draft=draft, captain=self.o1, pick_number=1
        )
        c_round = DraftRound.objects.create(draft=draft, captain=self.c, pick_number=2)
        before = self.team_state(self.other)

        change = self.replace(self.o1)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.o1.pk)
        self.assertIn(self.o1.pk, self.member_pks(team))
        self.assertEqual(self.team_state(self.other), before)
        self.assertEqual(
            change.log.details["draft_rounds_skipped_reason"],
            "old_captain_leads_other_team",
        )
        captains = dict(DraftRound.objects.nocache().values_list("pk", "captain_id"))
        self.assertEqual(captains[o1_round.pk], self.o1.pk)
        self.assertEqual(captains[c_round.pk], self.c.pk)

    def test_player_of_eliminated_team_rounds_keep_team(self) -> None:
        draft = Draft.objects.create(
            tournament=self.tournament,
            state=TeamDraftState.COMPLETED,
            draft_style="snake",
        )
        self.set_fields(self.team, draft_order=1)
        self.set_fields(self.other, draft_order=2)
        draft.build_rounds()
        rounds = DraftRound.objects.nocache().filter(draft=draft)
        own = set(rounds.filter(captain=self.c).values_list("pk", flat=True))
        others = set(rounds.filter(captain=self.o1).values_list("pk", flat=True))
        self.assertEqual((len(own), len(others)), (4, 4))
        eliminate(self.other, 3)

        change = self.replace(self.o1)

        self.assertEqual(
            change.log.details["draft_rounds_skipped_reason"],
            "old_captain_leads_other_team",
        )
        expected = dict.fromkeys(own, self.team.pk)
        for path, team_pks in _round_team_pks(self.tournament, own).items():
            with self.subTest(path=path):
                self.assertEqual(team_pks, expected)

    def test_player_of_live_team_refused(self) -> None:
        before = self.team_state(self.team)

        with self.assertRaises(TeamManagementError) as ctx:
            self.replace(self.o1)

        self.assertEqual(ctx.exception.code, "on_other_team")
        self.assertEqual(self.team_state(self.team), before)
        self.assertFalse(self.operation_logs().exists())

    def test_dropout_on_live_team_elsewhere_refused(self) -> None:
        self.team.left_members.add(self.o1)
        self.mark_operation()
        for label, captain in (("ghost", self.outsider), ("none", None)):
            with self.subTest(captain=label):
                if captain is None:
                    self.set_fields(self.team, captain=None)
                else:
                    legacy_set_captain(self.team, captain)
                before = self.team_state(self.team)

                with self.assertRaises(TeamManagementError) as ctx:
                    self.replace(self.o1)

                self.assertEqual(ctx.exception.code, "on_other_team")
                self.assertEqual(self.team_state(self.team), before)
                self.assertFalse(self.operation_logs().exists())

    def test_deputy_promoted_clears_deputy(self) -> None:
        self.replace(self.d)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.d.pk)
        self.assertIsNone(team.deputy_captain_id)
        self.assertEqual(_problems(team), {})

    def test_ghost_deputy_left_untouched_and_succeeds(self) -> None:
        self.make_ghost_deputy(self.team, self.outsider)

        self.replace(self.m1)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.m1.pk)
        self.assertEqual(team.deputy_captain_id, self.outsider.pk)

    def test_same_member_captain_already_captain(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.replace(self.c)
        self.assertEqual(ctx.exception.code, "already_captain")
        self.assertFalse(self.operation_logs().exists())

    def test_same_ghost_captain_reseated_as_member(self) -> None:
        self.drop_member_silently(self.team, self.c)

        change = self.replace(self.c)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.c.pk)
        self.assertIn(self.c.pk, self.member_pks(team))
        self.assertNotIn(self.c.pk, self.left_pks(team))
        self.assertEqual(_problems(team), {})
        self.assertNotIn("draft_rounds_updated", change.log.details)

    def test_no_captain_outgoing_none(self) -> None:
        self.set_fields(self.team, captain=None)

        change = self.replace(self.m1)

        self.assertEqual(self.refresh(self.team).captain_id, self.m1.pk)
        self.assertEqual(change.log.details["outgoing"], "none")
        self.assertIsNone(change.log.details["replacing_user_id"])
        self.assertEqual(self.left_pks(self.team), set())

    def test_ghost_outgoing_not_member_no_removal(self) -> None:
        self.make_ghost_captain(self.team, self.outsider)
        members = self.member_pks(self.team)

        change = self.replace(self.m1)

        self.assertEqual(self.refresh(self.team).captain_id, self.m1.pk)
        self.assertEqual(change.log.details["outgoing"], "not_member")
        self.assertEqual(change.log.details["replacing_user_id"], self.outsider.pk)
        self.assertEqual(self.member_pks(self.team), members)
        self.assertEqual(self.left_pks(self.team), set())

    def test_single_member_team_never_empties(self) -> None:
        solo = Team.objects.create(
            tournament=self.tournament, name="Solo", captain=self.m2
        )
        for team in Team.objects.nocache().filter(members=self.m2):
            legacy_remove_member(team, self.m2)
        solo.members.add(self.m2)
        newcomer = self.make_user("roster_newcomer")

        change = self.replace(newcomer, team=solo)

        self.assertEqual(self.member_pks(solo), {newcomer.pk})
        self.assertEqual(self.refresh(solo).captain_id, newcomer.pk)
        self.assertEqual(self.left_pks(solo), {self.m2.pk})
        self.assertEqual(change.log.details["outgoing"], "dropped")

    def test_repeat_takeover(self) -> None:
        eliminate(self.other, 4)
        self.replace(self.o1)
        self.assertEqual(self.refresh(self.team).captain_id, self.o1.pk)

        self.replace(self.outsider)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.outsider.pk)
        self.assertEqual(self.left_pks(team), {self.c.pk, self.o1.pk})
        other = self.refresh(self.other)
        self.assertEqual(other.captain_id, self.o1.pk)
        self.assertIn(self.o1.pk, self.member_pks(other))
        self.assertEqual(
            TeamLog.objects.filter(
                team_snapshot_id=self.team.pk, action=TeamLogAction.REPLACE_CAPTAIN
            ).count(),
            2,
        )

    def test_replace_twice_sequential_keeps_single_captain(self) -> None:
        first = self.replace(self.m1)
        second = self.replace(self.m2)

        team = self.refresh(self.team)
        self.assertEqual(team.captain_id, self.m2.pk)
        self.assertEqual(self.left_pks(team), {self.c.pk, self.m1.pk})
        self.assertEqual(self.member_pks(team), {self.d.pk, self.m2.pk})
        self.assertEqual(first.log.details["replacing_user_id"], self.c.pk)
        self.assertEqual(second.log.details["replacing_user_id"], self.m1.pk)
        self.assertEqual(_problems(team), {})

    def test_no_mmr_succession(self) -> None:
        self.set_fields(self.team, deputy_captain=None)
        ensure_org_user(self.m2, self.org, mmr=12000)

        change = self.replace(self.m1)

        self.assertEqual(self.refresh(self.team).captain_id, self.m1.pk)
        self.assertNotIn("succession", change.log.details)

    def test_eligibility_override_required_then_acknowledged(self) -> None:
        user = self.gate_event()
        codes = unmet_codes(Event.objects.get(pk=self.event.pk), user)
        self.assertTrue(codes)

        with self.assertRaises(OverrideRequired) as ctx:
            self.replace(user)
        self.assertCountEqual([v.code for v in ctx.exception.violations], codes)
        self.assertFalse(self.operation_logs().exists())
        self.assertEqual(self.refresh(self.team).captain_id, self.c.pk)

        change = self.replace(
            user, reason="verified by staff", acknowledged_codes=codes
        )

        self.assertEqual(self.refresh(self.team).captain_id, user.pk)
        self.assertCountEqual(change.overridden, codes)
        self.assertCountEqual(self.only_log().override_rules, codes)

    def test_existing_member_skips_eligibility(self) -> None:
        user = self.gate_event()
        self.team.members.add(user)

        self.replace(user)

        self.assertEqual(self.refresh(self.team).captain_id, user.pk)

    def test_blank_reason_reason_required(self) -> None:
        with self.assertRaises(TeamManagementError) as ctx:
            self.replace(self.m1, reason="")
        self.assertEqual(ctx.exception.code, "reason_required")
        self.assertEqual(self.refresh(self.team).captain_id, self.c.pk)
        self.assertFalse(self.operation_logs().exists())

    def test_no_system_succession_rows(self) -> None:
        draft = Draft.objects.create(
            tournament=self.tournament,
            state=TeamDraftState.DRAFTING,
            draft_style="snake",
        )
        DraftRound.objects.create(draft=draft, captain=self.c, pick_number=1)

        change = self.replace(self.m1)

        self.assertEqual(self.operation_logs().count(), 1)
        self.assertFalse(
            TeamLog.objects.filter(action=TeamLogAction.SYSTEM_SUCCESSION).exists()
        )
        self.assertEqual(change.log.details["draft_rounds_updated"], 1)

    def test_herodraft_ready_reset_when_rounds_skipped(self) -> None:
        eliminate(self.other, 3)
        game = Game.objects.create(tournament=self.tournament)
        herodraft = HeroDraft.objects.create(
            game=game, state=HeroDraftState.WAITING_FOR_CAPTAINS
        )
        DraftTeam.objects.create(
            draft=herodraft, tournament_team=self.team, is_ready=True, is_connected=True
        )

        with patch.object(team_management, "broadcast_herodraft_state") as spy:
            with self.captureOnCommitCallbacks(execute=True):
                change = self.replace(self.o1)

        self.assertEqual(
            change.log.details["draft_rounds_skipped_reason"],
            "old_captain_leads_other_team",
        )
        own = DraftTeam.objects.nocache().get(
            draft=herodraft, tournament_team=self.team
        )
        self.assertFalse(own.is_ready)
        self.assertFalse(own.is_connected)
        spy.assert_called_once()
        self.assertEqual(spy.call_args.args[0].pk, herodraft.pk)
        self.assertEqual(spy.call_args.args[1], "team_changed")
