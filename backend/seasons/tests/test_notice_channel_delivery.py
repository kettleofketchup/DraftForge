from collections.abc import Callable
from datetime import timedelta
from typing import Any
from unittest import mock

import requests
from django.db.models import F
from django.test import SimpleTestCase, override_settings
from structlog.testing import capture_logs

from discordbot import utils
from discordbot.delivery_types import SendOutcome, SendResult
from discordbot.models import DiscordDM, DiscordMessageLog
from discordbot.tests.ledger_bridge import ledger_bridge
from org.models import Organization
from seasons.api_schemas import NoticeProblem
from seasons.models import Season, SeasonNotice
from seasons.notices.plan import (
    LEASE,
    StaleAttempt,
    finish_notice,
    plan_notice,
    start_channel,
)
from seasons.notices.reminders import create_due_reminders
from seasons.notices.schemas import (
    ChannelReport,
    DmReport,
    DmResult,
    FinishBody,
    NoticeFacts,
    PlanOut,
)
from seasons.services.notifications import notice_problems
from seasons.services.reschedule import staff_set_time
from seasons.tasks import _OUTCOMES, deliver_season_notice
from seasons.tests.fixtures import make_season
from seasons.tests.test_notice_reminders import (
    CHANGED,
    DAY,
    HOUR,
    MINUTE,
    REMINDER,
    ReminderCase,
    config,
    reminder,
)

GUILD = "200000000000000001"
OTHER_GUILD = "200000000000000002"
CHANNEL = "100000000000000001"
DEFAULT_CHANNEL = "100000000000000002"
ROLE = "300000000000000001"
MESSAGE = "400000000000000001"
ROLES = "discordbot.services.roles.guild_roles"


def response(status: int, data: object) -> requests.Response:
    result = requests.Response()
    result.status_code = status
    result.json = lambda **_: data  # type: ignore[method-assign]
    return result


def sent(status: str = "sent") -> DmReport:
    return DmReport(results=[DmResult(user_id=1, status=status, from_ledger=True)])


class WorkerDied(BaseException):
    pass


class ChannelCase(ReminderCase):
    def setUp(self) -> None:
        super().setUp()
        Organization.objects.filter(pk=self.org.pk).update(discord_server_id=GUILD)
        self.roles: mock.MagicMock = self.enterContext(
            mock.patch(ROLES, return_value=[{"id": ROLE, "mentionable": True}])
        )

    def channel_config(self, delivery: str = "both", **fields: object) -> None:
        self.configure(
            reminder(**{"delivery": delivery, "channel_id": CHANNEL, **fields})
        )

    def due(self, delivery: str = "both", **fields: object) -> SeasonNotice:
        self.channel_config(delivery, **fields)
        self.match = self.match_in(DAY)
        self.assertEqual(create_due_reminders(self.now), 1)
        return SeasonNotice.objects.latest("pk")

    def plan(self, notice: SeasonNotice, after: timedelta = timedelta()) -> PlanOut:
        return plan_notice(notice.pk, now=self.now + after)

    def start(self, notice: SeasonNotice, token: str) -> bool:
        return start_channel(notice.pk, token, now=self.now)

    def finish(
        self,
        notice: SeasonNotice,
        token: str,
        outcome: str | None,
        dm: DmReport | None = None,
        after: timedelta = timedelta(),
    ) -> None:
        channel = None if outcome is None else ChannelReport(outcome=outcome)
        finish_notice(
            notice.pk,
            FinishBody(attempt_token=token, dm=dm, channel=channel),
            now=self.now + after,
        )

    def assert_state(
        self, notice: SeasonNotice, status: str, channel: str, reason: str = ""
    ) -> None:
        notice.refresh_from_db()
        self.assertEqual(
            (notice.status, notice.channel_state, notice.reason),
            (status, channel, reason),
        )


class RecordTests(ChannelCase):
    def set_config(self, *messages: dict[str, object], **fields: object) -> None:
        Season.objects.filter(pk=self.season.pk).update(
            notifications={**config(*messages), **fields}
        )

    def test_what_is_recorded_for_each_choice(self) -> None:
        for delivery, own, default, state in (
            ("dm", None, CHANNEL, "none"),
            ("both", None, None, "none"),
            ("both", None, DEFAULT_CHANNEL, "pending"),
            ("both", CHANNEL, None, "pending"),
            ("channel", CHANNEL, None, "pending"),
            ("channel", None, None, None),
        ):
            with self.subTest(delivery=delivery, own=own, default=default):
                SeasonNotice.objects.all().delete()
                self.set_config(
                    reminder(delivery=delivery, channel_id=own), channel_id=default
                )
                self.match_in(DAY)
                create_due_reminders(self.now)
                states = list(
                    SeasonNotice.objects.values_list("channel_state", flat=True)
                )
                self.assertEqual(states, [] if state is None else [state] * len(states))
                self.assertEqual(bool(states), state is not None)

    def test_own_channel_overrides_the_default(self) -> None:
        for own, used in ((CHANNEL, CHANNEL), (None, DEFAULT_CHANNEL)):
            with self.subTest(own=own):
                notice = self.due()
                self.set_config(
                    reminder(delivery="both", channel_id=own),
                    channel_id=DEFAULT_CHANNEL,
                )
                part = self.plan(notice).channel
                assert part is not None
                self.assertEqual((part.channel_id, part.guild_id), (used, GUILD))

    def moved(self, delivery: str, **fields: object) -> SeasonNotice | None:
        SeasonNotice.objects.all().delete()
        self.channel_config(delivery, **fields)
        match = self.match_in(2 * DAY)
        staff_set_time(match, self.admin, self.now + 3 * HOUR, now=self.now)
        self.assertTrue(SeasonNotice.objects.filter(message_key=CHANGED).exists())
        return SeasonNotice.objects.filter(message_key=REMINDER).first()

    def test_a_covered_move_still_posts_to_the_channel(self) -> None:
        for delivery in ("both", "channel"):
            with self.subTest(delivery=delivery):
                notice = self.moved(delivery)
                assert notice is not None
                facts = NoticeFacts.model_validate(notice.facts)
                self.assertTrue(facts.channel_only)
                plan = plan_notice(notice.pk)
                self.assertEqual(plan.action, "send", plan.reason)
                self.assertIsNone(plan.dm)
                self.assertIsNotNone(plan.channel)
        self.assertIsNone(self.moved("both", channel_id=None))
        self.assertIsNone(self.moved("dm"))

    def test_an_uncovered_move_keeps_the_dms(self) -> None:
        self.set_config(
            {"key": CHANGED, "recipients": "captains"},
            reminder(delivery="both", channel_id=CHANNEL),
        )
        match = self.match_in(2 * DAY)
        staff_set_time(match, self.admin, self.now + 3 * HOUR, now=self.now)
        notice = SeasonNotice.objects.get(message_key=REMINDER)
        self.assertNotIn("channel_only", notice.facts)
        self.assertIsNotNone(plan_notice(notice.pk).dm)


class PostContentTests(ChannelCase):
    def test_post_without_a_role(self) -> None:
        part = self.plan(self.due()).channel
        assert part is not None
        names = f"{self.a.name} vs {self.b.name}"
        self.assertEqual(part.content, f"{names} is coming up.")
        self.assertEqual(part.allowed_mentions, {"parse": []})
        self.assertEqual(part.embed["title"], "Match reminder")
        self.assertIn(names, str(part.embed["description"]))
        self.assertIn("/schedule", str(part.components))
        self.roles.assert_not_called()

    def test_role_is_the_only_mention_allowed(self) -> None:
        self.a.name = "@everyone <@&300000000000000009>"
        self.a.save(update_fields=["name"])
        part = self.plan(self.due(mention_role_id=ROLE)).channel
        assert part is not None
        self.assertTrue(part.content.startswith(f"<@&{ROLE}>\n"))
        self.assertNotIn("@everyone", part.content)
        self.assertEqual(part.content.count("<@"), 1)
        self.assertEqual(part.allowed_mentions, {"parse": [], "roles": [ROLE]})

    def test_role_that_may_not_be_mentioned_is_left_out(self) -> None:
        for name, answer in (
            ("gone", {"return_value": []}),
            ("protected", {"return_value": [{"id": ROLE, "mentionable": False}]}),
            ("unknown", {"side_effect": requests.ConnectionError("down")}),
        ):
            with self.subTest(name), mock.patch(ROLES, **answer):
                notice = self.due(mention_role_id=ROLE)
                with capture_logs() as logs:
                    plan = self.plan(notice)
                assert plan.channel is not None
                self.assertEqual(plan.action, "send")
                self.assertNotIn(ROLE, plan.channel.content)
                self.assertEqual(plan.channel.allowed_mentions, {"parse": []})
                self.assertIn(
                    ("season_notice_role_left_out", "warning"),
                    [(e["event"], e["log_level"]) for e in logs],
                )
                self.assertNotIn(ROLE, str(logs))

    def test_longest_text_leaves_room_for_the_role(self) -> None:
        notice = self.due(custom_text="{match} " * 62, mention_role_id=ROLE)
        self.a.name = "*" * 64
        self.a.save(update_fields=["name"])
        part = self.plan(notice).channel
        assert part is not None
        self.assertLessEqual(len(part.content), 2000)
        self.assertGreater(len(part.content), 1900)

    def test_no_player_is_named(self) -> None:
        Organization.objects.filter(pk=self.org.pk).update(members_private=True)
        part = self.plan(self.due(custom_text="{season} {league} {match}")).channel
        assert part is not None
        text = part.model_dump_json()
        for user in (*self.captains, *self.players):
            self.assertNotIn(user.username, text)


class AttemptTests(ChannelCase):
    def begin(self, notice: SeasonNotice, after: timedelta = timedelta()) -> str:
        plan = self.plan(notice, after)
        self.assertIsNotNone(plan.channel, plan.reason)
        self.assertTrue(
            start_channel(notice.pk, plan.attempt_token, now=self.now + after)
        )
        return plan.attempt_token

    def test_result_table_for_a_post(self) -> None:
        for outcome, status, state in (
            ("delivered", "done", "sent"),
            ("uncertain", "done", "uncertain"),
            ("failed", "pending", "pending"),
            ("unavailable", "pending", "pending"),
        ):
            with self.subTest(outcome=outcome):
                notice = self.due("channel")
                self.finish(notice, self.begin(notice), outcome)
                self.assert_state(notice, status, state)

    def test_failed_before_it_started(self) -> None:
        for outcome in ("failed", "unavailable"):
            with self.subTest(outcome=outcome):
                notice = self.due("channel")
                token = self.plan(notice).attempt_token
                self.finish(notice, token, outcome)
                self.assert_state(notice, "pending", "pending")
                self.assertEqual(notice.next_attempt_at, self.now + MINUTE)

    def test_last_attempt_fails_the_post(self) -> None:
        for outcome in ("failed", "unavailable"):
            with self.subTest(outcome=outcome):
                notice = self.due()
                after = timedelta()
                for wait in (1, 2, 4, 0):
                    token = self.plan(notice, after).attempt_token
                    dm = None if notice.dm_done else sent()
                    self.finish(notice, token, outcome, dm, after)
                    notice.refresh_from_db()
                    after += wait * MINUTE
                self.assert_state(notice, "failed", "failed", "channel_failed")
                self.assertTrue(notice.dm_done)

    def test_halves_are_retried_separately(self) -> None:
        notice = self.due()
        self.finish(notice, self.begin(notice), "delivered", sent("failed"))
        self.assert_state(notice, "pending", "sent")
        plan = self.plan(notice, MINUTE)
        self.assertIsNone(plan.channel)
        self.assertIsNotNone(plan.dm)
        self.finish(notice, plan.attempt_token, None, sent(), MINUTE)
        self.assert_state(notice, "done", "sent")

        notice = self.due()
        self.finish(notice, self.begin(notice), "failed", sent())
        plan = self.plan(notice, MINUTE)
        self.assertIsNone(plan.dm)
        self.assertIsNotNone(plan.channel)

    def test_start_needs_the_current_token_and_happens_once(self) -> None:
        notice = self.due("channel")
        old = self.plan(notice).attempt_token
        new = self.plan(notice, LEASE).attempt_token
        self.assertFalse(self.start(notice, old))
        self.assertFalse(self.start(notice, ""))
        self.assertTrue(self.start(notice, new))
        self.assertFalse(self.start(notice, new))
        self.assert_state(notice, "pending", "sending")
        with self.assertRaises(StaleAttempt):
            self.finish(notice, old, "failed")
        self.assert_state(notice, "pending", "sending")

    def test_start_is_refused_once_the_lease_is_over(self) -> None:
        notice = self.due("channel")
        token = self.plan(notice).attempt_token
        self.assertFalse(start_channel(notice.pk, token, now=self.now + LEASE))
        self.assert_state(notice, "pending", "pending")

    def test_lost_worker_after_start(self) -> None:
        for success, state in (
            (True, "sent"),
            (None, "uncertain"),
            (False, "uncertain"),
        ):
            for delivery in ("channel", "both"):
                with self.subTest(success=success, delivery=delivery):
                    DiscordMessageLog.objects.all().delete()
                    notice = self.due(delivery)
                    self.begin(notice)
                    DiscordMessageLog.objects.create(
                        channel_id=CHANNEL,
                        embed_data={},
                        source="season_notice",
                        source_id=notice.pk,
                        success=success,
                    )
                    plan = self.plan(notice, LEASE)
                    self.assertIsNone(plan.channel)
                    if delivery == "channel":
                        self.assertEqual(plan.action, "drop")
                        self.assert_state(notice, "done", state)
                        continue
                    self.finish(notice, plan.attempt_token, None, sent(), LEASE)
                    self.assert_state(notice, "done", state)

    def test_final_states_never_change(self) -> None:
        for state in ("sent", "uncertain"):
            for outcome in ("failed", "unavailable", "delivered", "uncertain"):
                with self.subTest(state=state, outcome=outcome):
                    notice = self.due()
                    SeasonNotice.objects.filter(pk=notice.pk).update(
                        channel_state=state
                    )
                    plan = self.plan(notice)
                    self.assertIsNone(plan.channel)
                    self.assertFalse(self.start(notice, plan.attempt_token))
                    self.finish(notice, plan.attempt_token, outcome, sent())
                    self.assert_state(notice, "done", state)

    def test_missing_report_never_posts_again(self) -> None:
        notice = self.due("channel")
        self.finish(notice, self.begin(notice), None)
        self.assert_state(notice, "done", "uncertain")

    def test_nobody_to_message_still_posts(self) -> None:
        notice = self.due()
        for team in (self.a, self.b):
            team.members.update(active=False, left_reason="removed")
        plan = self.plan(notice)
        self.assertIsNone(plan.dm)
        self.assertIsNotNone(plan.channel)

    def test_expired_after_a_failed_try_is_a_problem(self) -> None:
        notice = self.due("channel")
        self.finish(notice, self.plan(notice).attempt_token, "failed")
        self.plan(notice, HOUR)
        self.assert_state(notice, "dropped", "failed", "expired")
        untried = self.due("channel")
        self.plan(untried, HOUR)
        self.assert_state(untried, "dropped", "pending", "expired")

    def test_switched_to_dm_after_it_was_recorded(self) -> None:
        notice = self.due("channel")
        self.channel_config("dm")
        plan = self.plan(notice)
        self.assertIsNone(plan.channel)
        self.assertIsNotNone(plan.dm)
        self.assert_state(notice, "pending", "none")

    def test_server_unlinked_after_it_was_recorded(self) -> None:
        for delivery, action in (("channel", "drop"), ("both", "send")):
            with self.subTest(delivery=delivery):
                notice = self.due(delivery)
                Organization.objects.update(discord_server_id=None)
                plan = self.plan(notice)
                self.assertEqual((plan.action, plan.channel), (action, None))
                notice.refresh_from_db()
                self.assertEqual(notice.channel_state, "failed")
                Organization.objects.update(discord_server_id=GUILD)


class OutcomeTests(SimpleTestCase):
    def test_every_send_outcome_is_mapped(self) -> None:
        self.assertEqual(
            {str(k): v for k, v in _OUTCOMES.items()},
            {
                "delivered": "delivered",
                "already_sent": "delivered",
                "failed": "failed",
                "uncertain": "uncertain",
                "in_flight": "unavailable",
                "unavailable": "unavailable",
            },
        )
        self.assertEqual(set(_OUTCOMES), set(SendOutcome))


@override_settings(TEST=False, DISCORD_BOT_TOKEN="test-token")
class EndToEndTests(ChannelCase):
    def setUp(self) -> None:
        super().setUp()
        for n, user in enumerate((*self.captains, *self.players)):
            user.discordId = f"24349711390697062{n}"
            user.save(update_fields=["discordId"])
        self.calls: list[str] = []
        self.posts: list[dict[str, Any]] = []
        self.guild = GUILD
        self.created: Callable[[], requests.Response] = lambda: response(
            200, {"id": MESSAGE}
        )
        self.enterContext(ledger_bridge())
        self.enterContext(
            mock.patch("discordbot.utils._rate_limited_request", side_effect=self.http)
        )
        self.enterContext(
            mock.patch(
                "discordbot.dm.send._rate_limited_request", side_effect=self.dm_http
            )
        )

    def http(self, method: str, url: str, **kw: Any) -> requests.Response:
        if method == "GET":
            self.assertEqual(url, f"{utils.DISCORD_API_BASE}/channels/{CHANNEL}")
            return response(200, {"id": CHANNEL, "guild_id": self.guild, "type": 0})
        self.assertEqual(url, f"{utils.DISCORD_API_BASE}/channels/{CHANNEL}/messages")
        self.calls.append("post")
        self.posts.append(kw["json"])
        return self.created()

    def dm_http(self, method: str, url: str, **_: Any) -> requests.Response:
        if url.endswith("/messages"):
            self.calls.append("dm")
        return response(200, {"id": str(112233445566778899 + len(self.calls))})

    def deliver(self, notice: SeasonNotice) -> None:
        deliver_season_notice(notice.pk)
        notice.refresh_from_db()

    def pass_time(self, by: timedelta = LEASE) -> None:
        SeasonNotice.objects.update(
            lease_until=F("lease_until") - by, next_attempt_at=F("next_attempt_at") - by
        )

    def test_posts_first_then_sends_the_dms_once(self) -> None:
        notice = self.due(mention_role_id=ROLE)
        self.deliver(notice)
        self.deliver(notice)
        self.assertEqual(self.calls, ["post", "dm", "dm", "dm", "dm"])
        (payload,) = self.posts
        self.assertEqual(payload["allowed_mentions"], {"parse": [], "roles": [ROLE]})
        self.assert_state(notice, "done", "sent")
        row = DiscordMessageLog.objects.get()
        self.assertEqual(
            (row.source, row.source_id, row.success),
            ("season_notice", notice.pk, True),
        )

    def test_timeout_is_never_posted_again(self) -> None:
        def timeout() -> requests.Response:
            raise requests.Timeout

        self.created = timeout
        notice = self.due("channel")
        self.deliver(notice)
        self.pass_time()
        self.deliver(notice)
        self.assertEqual(len(self.posts), 1)
        self.assert_state(notice, "done", "uncertain")

    def test_local_limiter_timeout_is_retried(self) -> None:
        def no_token() -> requests.Response:
            raise utils.DiscordRateLimitTimeout("no token")

        self.created = no_token
        notice = self.due("channel")
        self.deliver(notice)
        self.assert_state(notice, "pending", "pending")
        self.assertIs(DiscordMessageLog.objects.get().success, False)
        self.created = lambda: response(200, {"id": MESSAGE})
        self.pass_time()
        self.deliver(notice)
        self.assert_state(notice, "done", "sent")

    def test_definite_failure_is_retried(self) -> None:
        notice = self.due("channel")
        self.created = lambda: response(500, {})
        self.deliver(notice)
        self.assert_state(notice, "pending", "pending")
        self.created = lambda: response(200, {"id": MESSAGE})
        self.pass_time()
        self.deliver(notice)
        self.assert_state(notice, "done", "sent")
        self.assertEqual(len(self.posts), 2)

    def test_worker_death_after_start_never_posts_twice(self) -> None:
        def die() -> requests.Response:
            raise WorkerDied

        self.created = die
        notice = self.due("channel")
        with self.assertRaises(WorkerDied):
            self.deliver(notice)
        self.pass_time()
        self.deliver(notice)
        self.assert_state(notice, "done", "uncertain")
        self.assertEqual(len(self.posts), 1)

    def test_lost_finish_after_a_post_is_settled_from_the_log(self) -> None:
        notice = self.due("channel")
        with mock.patch("seasons.internal_client.finish_notice", return_value=False):
            self.deliver(notice)
        self.assert_state(notice, "pending", "sending")
        self.pass_time()
        self.deliver(notice)
        self.assert_state(notice, "done", "sent")
        self.assertEqual(len(self.posts), 1)

    def test_lost_start_answer_is_retried(self) -> None:
        notice = self.due("channel")
        real = start_channel

        def lost(notice_id: int, token: str) -> bool:
            self.assertTrue(real(notice_id, token))
            return False

        with mock.patch("seasons.internal_client.start_channel", side_effect=lost):
            self.deliver(notice)
        self.assertEqual(self.posts, [])
        self.assert_state(notice, "pending", "pending")
        self.pass_time()
        self.deliver(notice)
        self.assertEqual(len(self.posts), 1)
        self.assert_state(notice, "done", "sent")

    def test_another_server_is_never_posted_to(self) -> None:
        notice = self.due("channel")
        Organization.objects.update(discord_server_id=OTHER_GUILD)
        for _ in range(4):
            self.deliver(notice)
            self.pass_time()
        self.assertEqual(self.posts, [])
        self.assert_state(notice, "failed", "failed", "channel_failed")
        (problem,) = notice_problems(self.season)
        self.assertEqual((problem.message_key, problem.reason), (REMINDER, "failed"))

    @override_settings(TEST=True)
    def test_test_mode_posts_nothing(self) -> None:
        with mock.patch("seasons.tasks.send_to_configured_channel") as send:
            notice = self.due("channel")
            self.deliver(notice)
            self.assert_state(notice, "dropped", "none", "test_mode")
            both = self.due()
            self.deliver(both)
            self.assert_state(both, "done", "none")
            self.assertTrue(both.dm_done)
        send.assert_not_called()
        self.assertEqual(self.posts, [])
        self.assertEqual(DiscordDM.objects.count(), 4)

    def test_claim_held_elsewhere_is_retried(self) -> None:
        notice = self.due("channel")
        with mock.patch(
            "seasons.tasks.send_to_configured_channel",
            return_value=SendResult(SendOutcome.IN_FLIGHT),
        ):
            self.deliver(notice)
        self.assert_state(notice, "pending", "pending")


class ProblemTests(ChannelCase):
    def problem(self, season: Season, minutes: int, state: str) -> SeasonNotice:
        notice = SeasonNotice.objects.create(
            season=season,
            message_key=REMINDER,
            key=f"{season.pk}:{minutes}:{state}",
            channel_state=state,
            expires_at=self.now,
            finished_at=self.now - minutes * MINUTE,
        )
        SeasonNotice.objects.filter(pk=notice.pk).update(
            created_at=self.now - minutes * MINUTE
        )
        return notice

    def test_last_five_of_the_season_newest_first(self) -> None:
        for minutes in range(7):
            self.problem(self.season, minutes, ("failed", "uncertain")[minutes % 2])
        for state in ("none", "pending", "sending", "sent"):
            self.problem(self.season, 0, state)
        self.problem(make_season(self.league), 0, "failed")
        problems = notice_problems(self.season)
        self.assertEqual(
            problems,
            [
                NoticeProblem(
                    message_key=REMINDER,
                    reason=("failed", "uncertain")[minutes % 2],
                    at=self.now - minutes * MINUTE,
                )
                for minutes in range(5)
            ],
        )

    def test_message_the_running_code_does_not_know_is_skipped(self) -> None:
        self.problem(self.season, 0, "failed")
        SeasonNotice.objects.update(message_key="season.gone")
        self.assertEqual(notice_problems(self.season), [])
