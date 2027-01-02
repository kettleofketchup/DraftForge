from datetime import timedelta
from typing import Any
from unittest import mock

from django.db.models import F
from django.test import SimpleTestCase, override_settings

from common.internal_client import transport
from discordbot.dm.send import DMOutcome, DMRequest
from discordbot.models import DiscordDM, DMKind, DMStatus, DMSubject
from discordbot.tests.ledger_bridge import ledger_bridge
from notifications.dispatch import send_member_message
from notifications.models import MessageDelivery
from notifications.tests.fakes import plan_everyone
from seasons.models import SeasonNotice
from seasons.notices.plan import LEASE
from seasons.notices.schemas import DmPart, PlanOut
from seasons.tasks import deliver_season_notice, sweep_season_notices
from seasons.tests.test_notice_plan import APPROVED, NoticeCase

CLIENT = "seasons.tasks.internal_client"
DISCORD_ID = "243497113906970625"
PLAN = PlanOut(
    action="send",
    message_key=APPROVED,
    attempt_token="tok",
    dm=DmPart(
        user_ids=[7],
        organization_id=3,
        season_id=5,
        content="Hi",
        components=[{"type": 1, "components": []}],
        context={"notice_id": 9, "message_key": APPROVED, "team_id": 1},
    ),
)


def outcome(status: Any, **kw: Any) -> DMOutcome:
    return DMOutcome(
        status=status,
        ledger_id=1,
        message_id=None,
        channel_id=None,
        error_code=None,
        **kw,
    )


class DeliverTests(SimpleTestCase):
    def deliver(
        self, plan: PlanOut | None, result: DMOutcome, *, finished: bool = True
    ) -> tuple[mock.MagicMock, mock.MagicMock, mock.MagicMock]:
        with (
            mock.patch(f"{CLIENT}.plan_notice", return_value=plan),
            mock.patch(f"{CLIENT}.finish_notice", return_value=finished) as finish,
            mock.patch("notifications.dispatch.send_dm", return_value=result) as send,
            plan_everyone({7: DISCORD_ID}),
            mock.patch(
                "seasons.tasks.send_member_message", side_effect=send_member_message
            ) as dispatch,
        ):
            deliver_season_notice(9)
        return send, finish, dispatch

    def test_sends_through_the_dispatcher_and_reports(self) -> None:
        send, finish, dispatch = self.deliver(PLAN, outcome(DMStatus.SENT))
        self.assertEqual(dispatch.call_args.kwargs["dedupe_scope"], "season_notice:9")
        self.assertEqual(dispatch.call_args.kwargs["organization_id"], 3)
        request: DMRequest = send.call_args.args[0]
        self.assertEqual(request.kind, DMKind.SEASON_NOTICE)
        self.assertEqual(request.idempotency_key, "season_notice:9:user:7")
        self.assertEqual(request.subject, (DMSubject.SEASON, 5))
        self.assertEqual(request.allowed_mentions, {"parse": []})
        self.assertEqual((request.content, request.organization_id), ("Hi", 3))
        notice_id, body = finish.call_args.args
        self.assertEqual((notice_id, body.attempt_token), (9, "tok"))
        self.assertEqual(
            [r.model_dump() for r in body.dm.results],
            [
                {
                    "user_id": 7,
                    "status": "sent",
                    "from_ledger": True,
                    "ledger_status": None,
                }
            ],
        )

    def test_reports_the_ledger_status_of_a_duplicate(self) -> None:
        _, finish, _ = self.deliver(
            PLAN, outcome("duplicate", ledger_status=DMStatus.PENDING)
        )
        (result,) = finish.call_args.args[1].dm.results
        self.assertEqual(
            (result.status, result.ledger_status), ("duplicate", "pending")
        )

    def test_nothing_is_sent_without_a_send_plan(self) -> None:
        for plan in (
            None,
            PlanOut(action="refused", message_key=APPROVED, reason="leased"),
            PlanOut(action="drop", message_key=APPROVED, reason="expired"),
        ):
            with self.subTest(plan=plan):
                send, finish, _ = self.deliver(plan, outcome(DMStatus.SENT))
                send.assert_not_called()
                finish.assert_not_called()

    def test_refused_finish_is_logged(self) -> None:
        for status_code in (404, 409):
            with (
                self.subTest(status_code=status_code),
                mock.patch.object(
                    transport,
                    "post",
                    side_effect=[
                        mock.Mock(
                            status_code=200,
                            json=lambda: PLAN.model_dump(mode="json"),
                        ),
                        mock.Mock(status_code=status_code),
                    ],
                ),
                mock.patch(
                    "notifications.dispatch.send_dm",
                    return_value=outcome(DMStatus.SENT),
                ),
                plan_everyone({7: DISCORD_ID}),
                mock.patch("seasons.tasks.log.warning") as warning,
            ):
                deliver_season_notice(9)
                warning.assert_called_once()

    def test_task_limits_stay_below_the_lease(self) -> None:
        self.assertTrue(deliver_season_notice.acks_late)
        self.assertTrue(deliver_season_notice.reject_on_worker_lost)
        self.assertLess(deliver_season_notice.time_limit, LEASE.total_seconds())

    def test_sweep_queues_each_notice(self) -> None:
        with (
            mock.patch(f"{CLIENT}.sweep_notices", return_value=[4, 2]),
            mock.patch.object(deliver_season_notice, "delay") as delay,
        ):
            self.assertEqual(sweep_season_notices(), {"queued": 2})
        self.assertEqual([c.args for c in delay.call_args_list], [(4,), (2,)])


class WorkerDied(BaseException):
    pass


@override_settings(TEST=False, DISCORD_BOT_TOKEN="test-token")
class DeliveryEndToEndTests(NoticeCase):
    def setUp(self) -> None:
        self.cap_a.discordId = DISCORD_ID
        self.cap_a.save(update_fields=["discordId"])
        self.notice = self.decision()
        self.posted: list[dict[str, Any]] = []
        self.enterContext(ledger_bridge())
        self.enterContext(
            mock.patch(
                "discordbot.dm.send._rate_limited_request", side_effect=self.discord
            )
        )

    def discord(self, method: str, url: str, **kw: Any) -> mock.Mock:
        if url.endswith("/messages"):
            self.posted.append(kw["json"])
        response = mock.Mock(status_code=200)
        response.json.return_value = {"id": "112233445566778899"}
        return response

    def pass_time(self, by: timedelta) -> None:
        SeasonNotice.objects.update(
            lease_until=F("lease_until") - by,
            next_attempt_at=F("next_attempt_at") - by,
        )
        DiscordDM.objects.update(claimed_at=F("claimed_at") - by)

    def test_sends_once_when_the_task_is_delivered_twice(self) -> None:
        deliver_season_notice(self.notice.pk)
        deliver_season_notice(self.notice.pk)
        (payload,) = self.posted
        self.assertEqual(payload["allowed_mentions"], {"parse": []})
        self.assertIn(self.a.name, payload["content"])
        self.notice.refresh_from_db()
        self.assertEqual((self.notice.status, self.notice.attempts), ("done", 1))
        row = DiscordDM.objects.get()
        self.assertEqual(
            (row.kind, row.subject_type, row.subject_id, row.organization_id),
            ("season_notice", "season", self.season.pk, self.org.pk),
        )
        self.assertEqual(MessageDelivery.objects.get().status, "sent")

    def test_worker_death_after_the_claim_sends_once_later(self) -> None:
        with (
            mock.patch("discordbot.dm.send._deliver", side_effect=WorkerDied),
            self.assertRaises(WorkerDied),
        ):
            deliver_season_notice(self.notice.pk)
        self.assertEqual(DiscordDM.objects.get().status, DMStatus.PENDING)

        deliver_season_notice(self.notice.pk)
        self.assertEqual(self.posted, [])

        # The lease ends while the ledger claim is still held by the dead worker.
        SeasonNotice.objects.update(lease_until=None)
        deliver_season_notice(self.notice.pk)
        self.assertEqual(self.posted, [])
        self.notice.refresh_from_db()
        self.assertEqual((self.notice.status, self.notice.attempts), ("pending", 2))

        self.pass_time(timedelta(minutes=12, seconds=1))
        deliver_season_notice(self.notice.pk)
        deliver_season_notice(self.notice.pk)
        self.assertEqual(len(self.posted), 1)
        self.notice.refresh_from_db()
        self.assertEqual((self.notice.status, self.notice.attempts), ("done", 3))
