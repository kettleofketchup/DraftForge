from collections.abc import Callable, Sequence
from typing import Any
from unittest import mock

from django.test import SimpleTestCase

from discordbot.dm.send import DMOutcome, DMRequest
from discordbot.models import DMKind, DMStatus
from notifications import dispatch
from notifications.dispatch import MemberDM, Recipient, Target, send_member_message
from notifications.schemas import (
    PlanItem,
    PlanResponse,
    RecipientRef,
    RecordResponse,
    ResultBody,
)

KEY = "series.signup_reminder"


def _outcome(status: Any, ledger_id: int | None = 50, **kwargs: Any) -> DMOutcome:
    return DMOutcome(
        status=status,
        ledger_id=ledger_id,
        message_id=None,
        channel_id=None,
        error_code=kwargs.pop("error_code", None),
        **kwargs,
    )


def _render(recipient: Recipient, target: Target) -> MemberDM:
    return MemberDM(idempotency_key=f"k:{recipient.user_id}", content="hi")


class _Planner:
    """Stands in for plan_deliveries_remote: per-user outcomes, default send."""

    def __init__(self, plans: dict[int, dict[str, Any]] | None = None) -> None:
        self.plans = plans or {}
        self.calls: list[list[int]] = []
        self.next_id = 1000

    def __call__(
        self, key: str, recipients: Sequence[RecipientRef], **kwargs: Any
    ) -> PlanResponse | None:
        users = [r.user_id for r in recipients]
        self.calls.append([u for u in users if u is not None])
        items = []
        for index, user_id in enumerate(users):
            assert user_id is not None
            self.next_id += 1
            spec = {
                "outcome": "send",
                "delivery_id": self.next_id,
                **self.plans.get(user_id, {}),
            }
            items.append(
                PlanItem(
                    index=index,
                    user_id=user_id,
                    discord_user_id=f"{user_id}000",
                    **spec,
                )
            )
        return PlanResponse(
            message_key=key, items=items, essential=False, dm_fallback_ephemeral=True
        )


class DispatchTests(SimpleTestCase):
    def setUp(self) -> None:
        self.planner = _Planner()
        self.plan = self.enterContext(
            mock.patch.object(
                dispatch, "plan_deliveries_remote", side_effect=self.planner
            )
        )
        self.record = self.enterContext(
            mock.patch.object(
                dispatch,
                "record_results_remote",
                return_value=RecordResponse(updated=0, ignored=0),
            )
        )
        self.send = self.enterContext(
            mock.patch.object(dispatch, "send_dm", return_value=_outcome(DMStatus.SENT))
        )

    def _recorded(self) -> list[ResultBody]:
        return [b for c in self.record.call_args_list for b in c.args[0]]

    def _run(
        self, users: Sequence[int], render: Callable[..., MemberDM] = _render, **kw: Any
    ) -> dispatch.DispatchSummary:
        return send_member_message(
            KEY,
            [Recipient(u, label=f"user{u}") for u in users],
            organization_id=3,
            event_id=9,
            render=render,
            dedupe_scope="series.signup_reminder:9",
            **kw,
        )

    def test_sends_with_plan_discord_id_and_records_ledger_link(self) -> None:
        summary = self._run([1])
        req: DMRequest = self.send.call_args.args[0]
        self.assertEqual(
            (req.kind, req.discord_user_id, req.recipient_user_id, req.organization_id),
            (DMKind.SIGNUP_REMINDER, "1000", 1, 3),
        )
        self.assertEqual(req.idempotency_key, "k:1")
        [body] = self._recorded()
        self.assertEqual((body.status, body.dm_id), ("sent", 50))
        self.assertEqual(summary.delivered, 1)
        self.assertEqual(
            self.plan.call_args.kwargs,
            {
                "organization_id": 3,
                "event_id": 9,
                "tournament_id": None,
                "dedupe_scope": "series.signup_reminder:9",
            },
        )

    def test_unsent_plan_outcomes_skip_render_and_ledger(self) -> None:
        self.planner.plans = {
            1: {"outcome": "suppressed_opt_out"},
            2: {"outcome": "skipped_no_discord"},
            3: {"outcome": "duplicate", "existing_status": "sent"},
            4: {"outcome": "unknown_recipient", "delivery_id": None},
        }
        render = mock.Mock(side_effect=_render)
        summary = self._run([1, 2, 3, 4], render=render)
        render.assert_not_called()
        self.send.assert_not_called()
        self.record.assert_not_called()
        self.assertEqual(
            [r.status for r in summary.results],
            [
                "suppressed_opt_out",
                "skipped_no_discord",
                "duplicate",
                "unknown_recipient",
            ],
        )
        self.assertEqual(summary.opted_out, 1)
        self.assertEqual(summary.delivered, 1)
        self.assertEqual(summary.failed_labels(), ["user2", "user4"])

    def test_failed_records_error_code(self) -> None:
        self.send.return_value = _outcome(
            DMStatus.FAILED, error_code=50007, http_status=403
        )
        summary = self._run([1])
        [body] = self._recorded()
        self.assertEqual(
            (body.status, body.error_code, body.http_status, body.dm_id),
            ("failed", 50007, 403, 50),
        )
        self.assertEqual(summary.failed_labels(), ["user1"])

    def test_test_mode_records_skipped_test(self) -> None:
        self.send.return_value = _outcome(DMStatus.SKIPPED_TEST_MODE)
        summary = self._run([1])
        [body] = self._recorded()
        self.assertEqual(body.status, "skipped_test")
        self.assertEqual(summary.delivered, 1)

    def test_ledger_unavailable_leaves_delivery_pending(self) -> None:
        self.send.return_value = _outcome("ledger_unavailable", ledger_id=None)
        summary = self._run([1])
        self.record.assert_not_called()
        self.assertEqual(summary.unavailable, 1)
        self.assertEqual(summary.failed_labels(), ["user1"])

    def test_duplicate_send_mirrors_ledger_row(self) -> None:
        self.send.return_value = _outcome("duplicate", ledger_status=DMStatus.SENT)
        summary = self._run([1])
        [body] = self._recorded()
        self.assertEqual(
            (body.status, body.dm_id, body.http_status), ("sent", 50, None)
        )
        self.assertEqual(summary.delivered, 1)

    def test_pending_and_failed_duplicates_are_resent(self) -> None:
        self.planner.plans = {
            1: {
                "outcome": "duplicate",
                "existing_status": "pending",
                "delivery_id": 7,
                "decision": "send",
            },
            2: {
                "outcome": "duplicate",
                "existing_status": "failed",
                "delivery_id": 8,
                "decision": "send",
            },
            3: {
                "outcome": "duplicate",
                "existing_status": "unknown",
                "delivery_id": 9,
                "decision": "send",
            },
        }
        self._run([1, 2, 3])
        self.assertEqual(
            [c.args[0].recipient_user_id for c in self.send.call_args_list], [1, 2]
        )
        self.assertEqual([b.delivery_id for b in self._recorded()], [7, 8])

    def test_refused_resend_of_failed_keeps_stored_error(self) -> None:
        self.planner.plans = {
            1: {
                "outcome": "duplicate",
                "existing_status": "failed",
                "delivery_id": 8,
                "decision": "send",
            }
        }
        self.send.return_value = _outcome("duplicate", ledger_status=DMStatus.FAILED)
        self._run([1])
        self.record.assert_not_called()

    def test_unconfirmed_duplicate_of_member_who_opted_out_since(self) -> None:
        self.planner.plans = {
            1: {
                "outcome": "duplicate",
                "existing_status": "pending",
                "delivery_id": 7,
                "decision": "suppressed_opt_out",
            },
            2: {
                "outcome": "duplicate",
                "existing_status": "sent",
                "delivery_id": 8,
                "decision": "suppressed_opt_out",
            },
        }
        summary = self._run([1, 2])
        self.send.assert_not_called()
        self.assertEqual(
            [(b.delivery_id, b.status) for b in self._recorded()],
            [(7, "suppressed_opt_out")],
        )
        self.assertEqual(
            [r.status for r in summary.results], ["suppressed_opt_out", "duplicate"]
        )

    def test_record_failure_counts_as_unavailable(self) -> None:
        self.record.return_value = None
        summary = self._run([1, 2])
        self.assertEqual(summary.delivered, 2)
        self.assertEqual(summary.unavailable, 2)

    def test_recipient_by_discord_id(self) -> None:
        def planner(key: str, refs: Sequence[RecipientRef], **kw: Any) -> PlanResponse:
            self.assertEqual(
                refs[0].model_dump(), {"user_id": None, "discord_id": "555"}
            )
            return PlanResponse(
                message_key=key,
                items=[
                    PlanItem(
                        index=0,
                        user_id=4,
                        outcome="send",
                        delivery_id=2,
                        discord_user_id="555",
                    )
                ],
                essential=False,
                dm_fallback_ephemeral=True,
            )

        self.plan.side_effect = planner
        render = mock.Mock(side_effect=_render)
        send_member_message(
            KEY, [Recipient(discord_id="555")], organization_id=None, render=render
        )
        self.assertEqual(self.send.call_args.args[0].recipient_user_id, 4)
        self.assertEqual(render.call_args.args[1], Target(4, "555"))

    def test_chunks_of_100(self) -> None:
        summary = self._run(list(range(1, 251)))
        self.assertEqual([len(c) for c in self.planner.calls], [100, 100, 50])
        self.assertEqual(self.record.call_count, 3)
        self.assertEqual(summary.delivered, 250)

    def test_repeated_recipient_planned_once(self) -> None:
        summary = self._run([1, 2, 1])
        self.assertEqual(self.planner.calls, [[1, 2]])
        self.assertEqual(len(summary.results), 2)

    def test_auth_rejection_stops_batch_after_recording(self) -> None:
        self.send.side_effect = [
            _outcome(DMStatus.SENT),
            _outcome(DMStatus.FAILED, auth_rejected=True),
        ]
        summary = self._run(list(range(1, 151)))
        self.assertTrue(summary.auth_rejected)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(len(self.planner.calls), 1)
        self.assertEqual([b.status for b in self._recorded()], ["sent", "failed"])

    def test_plan_unavailable_sends_nothing(self) -> None:
        self.plan.side_effect = None
        self.plan.return_value = None
        summary = self._run([1, 2])
        self.send.assert_not_called()
        self.assertEqual(summary.unavailable, 2)
        self.assertEqual(summary.delivered, 0)

    def test_exception_still_records_earlier_sends(self) -> None:
        self.send.side_effect = [_outcome(DMStatus.SENT), RuntimeError("boom")]
        with self.assertRaises(RuntimeError):
            self._run([1, 2])
        self.assertEqual([b.status for b in self._recorded()], ["sent"])

    def test_on_outcome_and_on_claimed_are_passed(self) -> None:
        hook = mock.Mock()
        seen: list[tuple[int, str]] = []

        def render(recipient: Recipient, target: Target) -> MemberDM:
            return MemberDM(idempotency_key="k", content="x", on_claimed=hook)

        self._run(
            [1],
            render=render,
            on_outcome=lambda r, o: seen.append((r.user_id, o.status)),
        )
        self.assertIs(self.send.call_args.kwargs["on_claimed"], hook)
        self.assertEqual(seen, [(1, DMStatus.SENT)])

    def test_unmapped_key_raises_before_planning(self) -> None:
        with self.assertRaises(ValueError):
            send_member_message(
                "rsvp.promotion", [Recipient(1)], organization_id=None, render=_render
            )
        self.plan.assert_not_called()
