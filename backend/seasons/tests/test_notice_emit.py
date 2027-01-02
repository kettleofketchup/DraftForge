import os
import socket
from collections.abc import Callable
from datetime import timedelta
from time import monotonic
from unittest.mock import MagicMock, call, patch

from django.db import transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from structlog.testing import capture_logs

from app.models import CustomUser
from common.celery_publish import publish_task
from config.celery import app as celery_app
from seasons.api_schemas import MemberRef, ReportedGame, TeamDecision
from seasons.models import (
    RescheduleProposal,
    Season,
    SeasonMatch,
    SeasonNotice,
    SeasonTeam,
    SeasonTeamMember,
)
from seasons.models.choices import NoticeStatus
from seasons.notices.emit import NoticeItem, emit, emit_many, stamp
from seasons.notices.plan import plan_notice
from seasons.notices.schemas import (
    MessageConfig,
    NoticeFacts,
    NotificationConfig,
    default_notifications,
    disabled_notifications,
)
from seasons.services.lifecycle import transition
from seasons.services.registration import add_member, decide, remove_member
from seasons.services.reschedule import propose, respond
from seasons.services.results import report
from seasons.services.withdrawal import withdraw_team
from seasons.tasks import deliver_season_notice
from seasons.tests.fixtures import (
    make_match,
    make_org_league,
    make_org_member,
    make_season,
    make_team,
)
from seasons.types import SeasonMessageKeyLiteral
from user.discord_accounts import merge_discord_accounts

PUBLISH = "seasons.notices.emit.publish_task"
INSERT = "seasons.notices.emit.SeasonNotice.objects.get_or_create"
APPROVED = "season.team_approved"
REJECTED = "season.team_rejected"
REVIEW = "season.result_review"
PROPOSED = "season.reschedule_proposed"
DECLINED = "season.reschedule_declined"
CHANGED = "season.match_time_changed"
ADDED = "season.roster_added"
REMOVED = "season.roster_removed"
EMITTED: tuple[SeasonMessageKeyLiteral, ...] = (
    APPROVED,
    REJECTED,
    REVIEW,
    PROPOSED,
    DECLINED,
    CHANGED,
    ADDED,
    REMOVED,
)
DAY = timedelta(hours=24)


class EmitCase(TestCase):
    def setUp(self) -> None:
        patcher = patch(PUBLISH)
        self.publish: MagicMock = patcher.start()
        self.addCleanup(patcher.stop)
        self.org, self.league = make_org_league()
        self.admin = make_org_member(self.org)
        self.league.admins.add(self.admin)
        self.notifications = default_notifications()

    def registration(self) -> tuple[Season, SeasonTeam]:
        season = make_season(
            self.league,
            notifications=self.notifications,
            status="registration_open",
            roster_min=1,
        )
        return season, make_team(season, make_org_member(self.org), status="pending")

    def live(self, starts_in: timedelta) -> tuple[Season, SeasonMatch]:
        season = make_season(
            self.league, notifications=self.notifications, status="regular_season"
        )
        a, b = (make_team(season, make_org_member(self.org)) for _ in range(2))
        at = timezone.now() + starts_in
        return season, make_match(season, a, b, scheduled_at=at, default_slot_at=at)

    def decide(self, team: SeasonTeam, status: str) -> SeasonTeam:
        return decide(team, self.admin, TeamDecision.model_validate({"status": status}))

    def report(self, match: SeasonMatch) -> SeasonMatch:
        assert match.team_a is not None
        game = ReportedGame(winner_team_id=match.team_a.pk)
        return report(match, match.team_a.captain, [game] * 2)

    def propose(self, match: SeasonMatch) -> RescheduleProposal:
        assert match.team_a is not None and match.scheduled_at is not None
        return propose(
            match, match.team_a.captain, match.scheduled_at + timedelta(hours=2)
        )


class EmitPointTests(EmitCase):
    def change_roster(
        self, message_key: str
    ) -> tuple[Season, str, NoticeFacts, CustomUser]:
        season, team = self.registration()
        player = make_org_member(self.org)
        if message_key == ADDED:
            ref = MemberRef(user_id=player.pk)
            member = add_member(team, self.admin, ref, "player", as_admin=True)
        else:
            member = SeasonTeamMember.objects.create(team=team, user=player)
            remove_member(team, self.admin, member, as_admin=True)
        facts = NoticeFacts(member_id=member.pk, actor_id=self.admin.pk, as_admin=True)
        return season, str(member.pk), facts, player

    def act(self, message_key: str) -> tuple[Season, str, NoticeFacts, CustomUser]:
        """Do the action; return its season, unique part, facts and addressee."""
        if message_key in (APPROVED, REJECTED):
            season, team = self.registration()
            team = self.decide(team, message_key.removeprefix("season.team_"))
            assert team.decided_at is not None and team.captain is not None
            return (
                season,
                f"{team.pk}:{stamp(team.decided_at)}",
                NoticeFacts(
                    team_id=team.pk,
                    actor_id=self.admin.pk,
                    decided_at=team.decided_at,
                ),
                team.captain,
            )
        if message_key == REVIEW:
            season, match = self.live(-timedelta(hours=1))
            match = self.report(match)
            assert match.reported_at is not None
            assert match.team_a is not None and match.team_b is not None
            return (
                season,
                f"{match.pk}:{stamp(match.reported_at)}",
                NoticeFacts(
                    match_id=match.pk,
                    actor_id=match.team_a.captain_id,
                    reported_at=match.reported_at,
                ),
                match.team_b.captain,
            )
        if message_key in (ADDED, REMOVED):
            return self.change_roster(message_key)
        season, match = self.live(timedelta(days=2))
        assert match.team_a is not None and match.team_b is not None
        if message_key in (DECLINED, CHANGED):
            proposal = RescheduleProposal.objects.create(
                match=match,
                proposed_by_team=match.team_a,
                proposed_by=match.team_a.captain,
                proposed_at=timezone.now() + timedelta(days=3),
            )
            now = timezone.now()
            respond(proposal, match.team_b.captain, message_key == CHANGED, now=now)
            if message_key == CHANGED:
                return (
                    season,
                    f"{match.pk}:{stamp(now)}",
                    NoticeFacts(
                        match_id=match.pk,
                        actor_id=match.team_b.captain_id,
                        old_time=match.scheduled_at,
                        new_time=proposal.proposed_at,
                        by_staff=False,
                    ),
                    match.team_a.captain,
                )
            return (
                season,
                str(proposal.pk),
                NoticeFacts(
                    match_id=match.pk,
                    proposal_id=proposal.pk,
                    actor_id=match.team_b.captain_id,
                    scheduled_at=match.scheduled_at,
                ),
                match.team_a.captain,
            )
        proposal = self.propose(match)
        return (
            season,
            str(proposal.pk),
            NoticeFacts(
                match_id=match.pk,
                proposal_id=proposal.pk,
                actor_id=match.team_a.captain_id,
            ),
            match.team_b.captain,
        )

    def test_each_action_records_one_notice_and_queues_it(self) -> None:
        for message_key in EMITTED:
            with self.subTest(message_key=message_key):
                SeasonNotice.objects.all().delete()
                self.publish.reset_mock()
                before = timezone.now()
                with self.captureOnCommitCallbacks(execute=True):
                    season, unique, facts, addressee = self.act(message_key)
                    self.publish.assert_not_called()
                after = timezone.now()

                notice = SeasonNotice.objects.get()
                self.assertEqual(notice.season_id, season.pk)
                self.assertEqual(notice.message_key, message_key)
                self.assertEqual(notice.key, f"{message_key}:{unique}")
                self.assertEqual(NoticeFacts.model_validate(notice.facts), facts)
                self.assertEqual(notice.status, NoticeStatus.PENDING)
                self.assertTrue(before + DAY <= notice.expires_at <= after + DAY)
                assert notice.enqueued_at is not None
                self.assertTrue(before <= notice.enqueued_at <= after)
                self.publish.assert_called_once_with(
                    deliver_season_notice, [notice.pk], 0
                )

                plan = plan_notice(notice.pk)
                self.assertEqual(plan.action, "send", plan.reason)
                assert plan.dm is not None
                self.assertEqual(plan.dm.user_ids, [addressee.pk])

    def test_nothing_is_recorded_when_switched_off(self) -> None:
        for message_key in EMITTED:
            message_off = NotificationConfig(
                messages=[MessageConfig(key=message_key, enabled=False)]
            ).model_dump(mode="json")
            for name, config in (
                ("message", message_off),
                ("master", disabled_notifications()),
            ):
                with (
                    self.subTest(message_key=message_key, off=name),
                    self.captureOnCommitCallbacks(execute=True),
                ):
                    self.notifications = config
                    self.act(message_key)
                self.assertFalse(SeasonNotice.objects.exists())
        self.publish.assert_not_called()

    def test_rolled_back_action_leaves_nothing(self) -> None:
        for message_key in EMITTED:
            with (
                self.subTest(message_key=message_key),
                self.captureOnCommitCallbacks(execute=True) as callbacks,
            ):
                with self.assertRaises(ZeroDivisionError), transaction.atomic():
                    self.act(message_key)
                    self.assertEqual(SeasonNotice.objects.count(), 1)
                    raise ZeroDivisionError
            self.assertEqual(callbacks, [])
            self.assertFalse(SeasonNotice.objects.exists())
        self.publish.assert_not_called()


class EmitFailureTests(EmitCase):
    def items(self, count: int) -> list[NoticeItem]:
        return [
            NoticeItem(key=APPROVED, unique=str(n), facts=NoticeFacts(team_id=n))
            for n in range(count)
        ]

    def test_same_fact_twice_is_one_notice(self) -> None:
        season, _ = self.registration()
        [item] = self.items(1)
        with self.captureOnCommitCallbacks(execute=True):
            emit(season, item)
            emit(season, item)
        self.assertEqual(SeasonNotice.objects.count(), 1)
        self.publish.assert_called_once()

    def test_item_expiry_wins_over_the_default(self) -> None:
        season, _ = self.registration()
        at = timezone.now() + timedelta(minutes=5)
        emit(season, NoticeItem(APPROVED, "1", NoticeFacts(team_id=1), expires_at=at))
        self.assertEqual(SeasonNotice.objects.get().expires_at, at)

    def test_failed_insert_does_not_stop_the_action(self) -> None:
        season, team = self.registration()
        with (
            patch(INSERT, side_effect=RuntimeError("database")),
            capture_logs() as logs,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.decide(team, "approved")
        team.refresh_from_db()
        self.assertEqual(team.status, "approved")
        self.assertFalse(SeasonNotice.objects.exists())
        self.publish.assert_not_called()
        [entry] = [e for e in logs if e["event"] == "season_notice_emit_failed"]
        self.assertEqual(entry["season_id"], season.pk)
        self.assertEqual(entry["message_keys"], [APPROVED])

    def test_failed_publish_leaves_the_notice_for_the_sweep(self) -> None:
        _, team = self.registration()
        self.publish.side_effect = OSError("broker")
        with (
            capture_logs() as logs,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.decide(team, "approved")
        team.refresh_from_db()
        self.assertEqual(team.status, "approved")
        self.assertEqual(SeasonNotice.objects.get().status, NoticeStatus.PENDING)
        self.assertIn("season_notice_enqueue_failed", [e["event"] for e in logs])

    def test_many_are_published_in_order(self) -> None:
        season, _ = self.registration()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            emit_many(season, self.items(7))
        self.assertEqual(len(callbacks), 1)
        ids = list(SeasonNotice.objects.order_by("pk").values_list("pk", flat=True))
        self.assertEqual(len(ids), 7)
        self.assertEqual(
            self.publish.mock_calls,
            [call(deliver_season_notice, [pk], 0) for pk in ids],
        )

    def test_many_stop_at_the_first_failed_publish(self) -> None:
        season, _ = self.registration()
        self.publish.side_effect = OSError("broker")
        with self.captureOnCommitCallbacks(execute=True):
            emit_many(season, self.items(7))
        self.publish.assert_called_once()
        self.assertEqual(SeasonNotice.objects.filter(status="pending").count(), 7)

    def test_hung_broker_costs_one_timeout(self) -> None:
        season, _ = self.registration()
        self.publish.side_effect = publish_task
        self.addCleanup(setattr, celery_app.conf, "task_always_eager", True)
        celery_app.conf.task_always_eager = False
        with socket.create_server(("127.0.0.1", 0)) as server:
            # The kernel completes the handshake; nobody ever answers.
            url = f"redis://127.0.0.1:{server.getsockname()[1]}/0"
            with (
                patch.dict(os.environ, {"CELERY_BROKER_WRITE_URL": url}),
                capture_logs() as logs,
            ):
                started = monotonic()
                with self.captureOnCommitCallbacks(execute=True):
                    emit_many(season, self.items(7))
                elapsed = monotonic() - started
            server.settimeout(1)
            server.accept()[0].close()
        self.assertLess(elapsed, 2)
        self.assertEqual(
            [e["event"] for e in logs].count("season_notice_enqueue_failed"), 1
        )
        self.assertEqual(SeasonNotice.objects.filter(status="pending").count(), 7)


class SilentPathTests(EmitCase):
    def discord_user(self, user: CustomUser, discord_id: str) -> CustomUser:
        user.discordId = discord_id
        user.save(update_fields=["discordId"])
        return user

    def forget(self, user: CustomUser) -> None:
        client = APIClient()
        client.force_authenticate(
            CustomUser.objects.create_superuser(username="emit_root", password="x")
        )
        response = client.delete(reverse("users-detail", args=[user.pk]))
        self.assertEqual(response.status_code, 204, response.content)

    def merge(self, drop: CustomUser) -> None:
        keep = make_org_member(self.org)
        merge_discord_accounts(
            self.discord_user(keep, "915901"), self.discord_user(drop, "915902")
        )

    def test_bulk_paths_record_nothing(self) -> None:
        paths: dict[str, Callable[[Season, SeasonTeam], object]] = {
            "withdrawal": lambda season, team: withdraw_team(team, self.admin),
            "cancellation": lambda season, team: transition(
                season, "cancelled", self.admin
            ),
            "merge": lambda season, team: self.merge(team.captain),
            "forget": lambda season, team: self.forget(team.captain),
        }
        for name, run in paths.items():
            with self.subTest(path=name):
                season, match = self.live(timedelta(days=2))
                assert match.team_a is not None
                with self.captureOnCommitCallbacks(execute=True):
                    run(season, match.team_a)
                self.assertFalse(SeasonNotice.objects.exists())
