"""notifications.interaction: interaction and reaction replies through the choke point."""

from typing import Any
from unittest import mock
from uuid import uuid4

import discord
from asgiref.sync import async_to_sync
from django.test import SimpleTestCase, TransactionTestCase, override_settings

from discordbot.dm.gateway import GatewayDMResult
from discordbot.dm.ledger import ClaimResult
from discordbot.dm.send import DMOutcome
from discordbot.models import DiscordDM, DMKind, DMStatus
from discordbot.tests.ledger_bridge import ledger_bridge
from events.eligibility_contract.schemas import SignupEventPresentation
from notifications import interaction as mod
from notifications.interaction import (
    UNREACHABLE_NOTICE,
    ReactionRecipient,
    ResponseChannel,
    reply_to_member,
    reply_to_reaction,
    signup_reply_key,
)
from notifications.models import (
    DeliveryStatus,
    MessageDelivery,
    NotificationPreference,
    OrgNotificationPolicy,
)
from notifications.policy import undeliverable_members
from notifications.registry import MessageKey
from notifications.schemas import PlanItem, PlanResponse, RecordResponse, ResultBody
from notifications.signup_replies import SignupReply
from notifications.tests.base import make_event, make_org, make_user

INTERACTION_ID = 4242
USER_ID = 12345
EVENT = SignupEventPresentation(event_id=31, title="Inhouse", url="https://x/events/31")
READY = EVENT.model_copy(update={"reachability_check": True})
RECEIPT = MessageKey.RSVP_SIGNUP_RECEIPT
REACHABILITY = MessageKey.RSVP_REACHABILITY_CHECK


def _interaction(*, done: bool = False) -> mock.MagicMock:
    interaction = mock.MagicMock(spec=discord.Interaction)
    interaction.id = INTERACTION_ID
    interaction.channel_id = 99
    interaction.user = mock.MagicMock()
    interaction.user.id = USER_ID
    interaction.user.create_dm = mock.AsyncMock()
    interaction.response = mock.MagicMock()
    interaction.response.is_done = mock.MagicMock(return_value=done)
    interaction.response.defer = mock.AsyncMock()
    interaction.delete_original_response = mock.AsyncMock()
    interaction.followup = mock.MagicMock()
    interaction.followup.send = mock.AsyncMock()
    return interaction


def _plan(outcome: str = "send", *, fallback: bool = True, **item: Any) -> PlanResponse:
    fields: dict[str, Any] = {"delivery_id": 70, **item}
    return PlanResponse(
        message_key=RECEIPT,
        items=[
            PlanItem(
                index=0,
                user_id=5,
                outcome=outcome,  # type: ignore[arg-type]
                discord_user_id=str(USER_ID),
                **fields,
            )
        ],
        essential=False,
        dm_fallback_ephemeral=fallback,
    )


def _forbidden() -> GatewayDMResult:
    return GatewayDMResult("forbidden", ledger_id=8, error_code=50007, http_status=403)


class SignupReplyKeyTests(SimpleTestCase):
    def test_reachability_only_for_signups_on_ready_check_events(self) -> None:
        self.assertEqual(signup_reply_key("signed_up", READY), REACHABILITY)
        self.assertEqual(signup_reply_key("signed_up", EVENT), RECEIPT)
        for result in ("tentative", "declined", "screenshot_saved", "refused"):
            with self.subTest(result=result):
                self.assertEqual(signup_reply_key(result, READY), RECEIPT)  # type: ignore[arg-type]


class ReplyToMemberTests(SimpleTestCase):
    def setUp(self) -> None:
        self.plan = self.enterContext(
            mock.patch.object(mod, "plan_deliveries_remote", return_value=_plan())
        )
        self.record = self.enterContext(
            mock.patch.object(
                mod,
                "record_results_remote",
                return_value=RecordResponse(updated=1, ignored=0),
            )
        )
        self.send = self.enterContext(
            mock.patch.object(
                mod,
                "send_interaction_dm",
                new=mock.AsyncMock(return_value=GatewayDMResult("sent", ledger_id=8)),
            )
        )

    def _reply(
        self, interaction: mock.MagicMock, key: MessageKey = RECEIPT, **kw: Any
    ) -> ResponseChannel:
        kw.setdefault("event", EVENT)
        kw.setdefault("result", "signed_up")
        kw.setdefault("content", "hi")
        return async_to_sync(reply_to_member)(interaction, key, **kw)

    def _recorded(self) -> ResultBody:
        self.record.assert_called_once()
        [body] = self.record.call_args.args[0]
        return body

    def test_dm_sent_records_sent_with_ledger_link(self) -> None:
        interaction = _interaction()
        channel = self._reply(interaction, REACHABILITY)
        self.assertEqual(channel, ResponseChannel.DM)
        interaction.response.defer.assert_awaited_once_with(
            ephemeral=True, thinking=True
        )
        args, kwargs = self.plan.call_args
        self.assertEqual(args[0], REACHABILITY)
        self.assertEqual(args[1][0].discord_id, str(USER_ID))
        self.assertEqual(
            (
                kwargs["organization_id"],
                kwargs["event_id"],
                kwargs["dedupe_scope"],
            ),
            (None, 31, f"interaction:{INTERACTION_ID}"),
        )
        sent = self.send.await_args.kwargs
        self.assertEqual(sent["kind"], DMKind.SIGNUP_CONFIRMATION)
        self.assertEqual(
            sent["idempotency_key"], f"signup_confirmation:interaction:{INTERACTION_ID}"
        )
        self.assertEqual(sent["content"], "hi")
        self.assertEqual(
            self._recorded(),
            ResultBody(delivery_id=70, status=DeliveryStatus.SENT, dm_id=8),
        )
        interaction.delete_original_response.assert_awaited_once()
        interaction.followup.send.assert_not_called()

    def test_dms_closed_falls_back_and_records_50007(self) -> None:
        self.send.return_value = _forbidden()
        interaction = _interaction()
        self.assertEqual(self._reply(interaction), ResponseChannel.EPHEMERAL)
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertEqual(kwargs["content"], f"<@{USER_ID}> hi")
        self.assertTrue(kwargs["ephemeral"])
        self.assertEqual(
            self._recorded(),
            ResultBody(
                delivery_id=70,
                status=DeliveryStatus.EPHEMERAL_FALLBACK,
                error_code=50007,
                http_status=403,
                dm_id=8,
            ),
        )
        interaction.delete_original_response.assert_not_called()

    def test_fallback_disabled_records_failed_and_sends_plain_notice(self) -> None:
        self.plan.return_value = _plan(fallback=False)
        self.send.return_value = _forbidden()
        interaction = _interaction()
        embed = discord.Embed(title="secret")
        self._reply(interaction, embed=embed)
        kwargs = interaction.followup.send.await_args.kwargs
        self.assertEqual(kwargs["content"], f"<@{USER_ID}> {UNREACHABLE_NOTICE}")
        self.assertIs(kwargs["embed"], discord.utils.MISSING)
        body = self._recorded()
        self.assertEqual(
            (body.status, body.error_code, body.dm_id),
            (DeliveryStatus.FAILED, 50007, 8),
        )

    def test_opted_out_replies_ephemerally_without_a_claim(self) -> None:
        self.plan.return_value = _plan("suppressed_opt_out")
        interaction = _interaction()
        self.assertEqual(self._reply(interaction), ResponseChannel.EPHEMERAL)
        self.send.assert_not_awaited()
        self.assertEqual(
            interaction.followup.send.await_args.kwargs["content"], f"<@{USER_ID}> hi"
        )
        self.assertEqual(
            self._recorded(),
            ResultBody(delivery_id=70, status=DeliveryStatus.EPHEMERAL_OPTED_OUT),
        )

    def test_other_send_outcomes_follow_the_dispatch_mapping(self) -> None:
        cases: dict[str, DeliveryStatus | None] = {
            "failed": DeliveryStatus.FAILED,
            "unknown": DeliveryStatus.UNKNOWN,
            "ledger_unavailable": None,
        }
        for outcome, status in cases.items():
            with self.subTest(outcome=outcome):
                self.record.reset_mock()
                self.send.return_value = GatewayDMResult(
                    outcome,  # type: ignore[arg-type]
                    ledger_id=None if status is None else 8,
                    error_code=50035 if outcome == "failed" else None,
                )
                interaction = _interaction()
                self.assertEqual(self._reply(interaction), ResponseChannel.EPHEMERAL)
                self.assertEqual(
                    interaction.followup.send.await_args.kwargs["content"],
                    f"<@{USER_ID}> hi",
                )
                if status is None:
                    self.record.assert_not_called()
                else:
                    self.assertEqual(self._recorded().status, status)

    def test_plan_unavailable_still_dms_without_record(self) -> None:
        self.plan.return_value = None
        self.assertEqual(self._reply(_interaction()), ResponseChannel.DM)
        self.send.assert_awaited_once()
        self.record.assert_not_called()

    def test_plan_unavailable_and_dms_closed_answers_ephemerally(self) -> None:
        self.plan.return_value = None
        self.send.return_value = _forbidden()
        interaction = _interaction()
        self.assertEqual(self._reply(interaction), ResponseChannel.EPHEMERAL)
        self.record.assert_not_called()
        self.assertEqual(
            interaction.followup.send.await_args.kwargs["content"], f"<@{USER_ID}> hi"
        )

    def test_unknown_member_still_dms_without_record(self) -> None:
        self.plan.return_value = _plan("unknown_recipient", delivery_id=None)
        self.assertEqual(self._reply(_interaction()), ResponseChannel.DM)
        self.send.assert_awaited_once()
        self.record.assert_not_called()

    def test_ephemeral_reply_is_sent_before_the_record(self) -> None:
        self.plan.return_value = _plan("suppressed_opt_out")
        calls: list[str] = []
        interaction = _interaction()
        interaction.followup.send.side_effect = lambda *a, **k: calls.append("reply")
        self.record.side_effect = lambda *a, **k: calls.append("record")
        self._reply(interaction)
        self.assertEqual(calls, ["reply", "record"])

    def test_duplicate_pending_row_is_resent(self) -> None:
        self.plan.return_value = _plan(
            "duplicate", existing_status="pending", decision="send"
        )
        self.assertEqual(self._reply(_interaction()), ResponseChannel.DM)
        self.assertEqual(self._recorded().status, DeliveryStatus.SENT)

    def test_ledger_duplicate_of_a_sent_dm_counts_as_delivered(self) -> None:
        self.send.return_value = GatewayDMResult(
            "duplicate", ledger_id=8, ledger_status=DMStatus.SENT
        )
        self.assertEqual(self._reply(_interaction()), ResponseChannel.DM)
        self.assertEqual(
            self._recorded(),
            ResultBody(delivery_id=70, status=DeliveryStatus.SENT, dm_id=8),
        )

    def test_skips_defer_when_already_acknowledged(self) -> None:
        interaction = _interaction(done=True)
        self._reply(interaction)
        interaction.response.defer.assert_not_called()


def _dm_channel() -> mock.AsyncMock:
    channel = mock.AsyncMock()
    channel.id = 555
    channel.send = mock.AsyncMock(return_value=mock.MagicMock(id=777))
    return channel


def _forbidden_error() -> discord.Forbidden:
    response = mock.MagicMock()
    response.status = 403
    err = discord.Forbidden(response, "code=50007")
    err.code = 50007
    return err


@override_settings(TEST=False, DISCORD_BOT_TOKEN="bot")
class ReplyRecordsDeliveryTests(TransactionTestCase):
    """Bot-side replies against the real internal API, ledger and delivery rows."""

    def setUp(self) -> None:
        super().setUp()
        self.user = make_user()
        self.org = make_org()
        self.event = make_event(self.org, self.user)
        self.presentation = SignupEventPresentation(
            event_id=self.event.pk, title=self.event.name, url="u"
        )
        self.enterContext(ledger_bridge())

    def _interaction(self, *, closed: bool = False) -> mock.MagicMock:
        interaction = _interaction()
        interaction.id = int(uuid4().int % 10**18)
        interaction.user.id = int(self.user.discordId)
        channel = _dm_channel()
        if closed:
            channel.send.side_effect = _forbidden_error()
        interaction.user.create_dm.return_value = channel
        return interaction

    def _reply(self, interaction: mock.MagicMock, key: MessageKey = RECEIPT) -> None:
        async_to_sync(reply_to_member)(
            interaction,
            key,
            event=self.presentation,
            result="signed_up",
            content="hi",
        )

    def test_sent_reply_writes_one_delivery_linked_to_its_dm(self) -> None:
        self._reply(self._interaction())
        row = MessageDelivery.objects.get()
        dm = DiscordDM.objects.get()
        self.assertEqual(
            (row.status, row.dm_id, row.event_id, row.organization_id),
            (DeliveryStatus.SENT, dm.pk, self.event.pk, self.org.pk),
        )
        self.assertEqual(row.message_key, RECEIPT)

    def test_closed_dms_record_fallback_and_make_member_undeliverable(self) -> None:
        self._reply(self._interaction(closed=True), REACHABILITY)
        row = MessageDelivery.objects.get()
        self.assertEqual(
            (row.status, row.error_code, row.dm_id, row.essential),
            (
                DeliveryStatus.EPHEMERAL_FALLBACK,
                50007,
                DiscordDM.objects.get().pk,
                True,
            ),
        )
        [member] = undeliverable_members(self.event.pk)
        self.assertEqual(
            (member.user_id, member.status), (self.user.pk, "ephemeral_fallback")
        )
        self._reply(self._interaction())
        self.assertEqual(undeliverable_members(self.event.pk), [])

    def test_opt_out_turns_receipt_ephemeral_but_not_reachability(self) -> None:
        OrgNotificationPolicy.objects.create(
            organization=self.org, opt_out_groups=["signup_receipts"]
        )
        NotificationPreference.objects.create(
            user=self.user, scope="group:signup_receipts", opted_out=True
        )
        receipt = self._interaction()
        self._reply(receipt)
        row = MessageDelivery.objects.get()
        self.assertEqual(row.status, DeliveryStatus.EPHEMERAL_OPTED_OUT)
        self.assertFalse(DiscordDM.objects.exists())
        receipt.followup.send.assert_awaited_once()

        self._reply(self._interaction(), REACHABILITY)
        essential = MessageDelivery.objects.get(message_key=REACHABILITY)
        self.assertEqual(essential.status, DeliveryStatus.SENT)
        self.assertTrue(essential.essential)


@override_settings(TEST=False, DISCORD_BOT_TOKEN="bot")
class ReplyToReactionTests(TransactionTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = make_user()
        self.org = make_org()
        self.event = make_event(self.org, self.user)
        self.enterContext(ledger_bridge())
        self.transport = self.enterContext(
            mock.patch("discordbot.dm.send._rate_limited_request")
        )

    def _send(
        self,
        discord_id: str,
        *,
        result: str = "signed_up",
        reply: SignupReply | None = None,
    ) -> DMOutcome | None:
        response = mock.MagicMock(status_code=200)
        response.json.return_value = {"id": "777", "channel_id": "555"}
        self.transport.return_value = response
        return async_to_sync(reply_to_reaction)(
            ReactionRecipient(discord_id, "123456789012345678", str(uuid4())),
            event=SignupEventPresentation(
                event_id=self.event.pk,
                title="t",
                url="u",
                reachability_check=True,
            ),
            result=result,  # type: ignore[arg-type]
            reply=reply or SignupReply("signed up"),
        )

    def test_opted_out_reactor_still_gets_the_refusal(self) -> None:
        OrgNotificationPolicy.objects.create(
            organization=self.org, opt_out_groups=["signup_receipts"]
        )
        NotificationPreference.objects.create(
            user=self.user, scope="group:signup_receipts", opted_out=True
        )
        refusal = SignupReply(None, discord.Embed(title="Can't sign up"))
        outcome = self._send(self.user.discordId, result="refused", reply=refusal)
        assert outcome is not None
        self.assertEqual(outcome.status, DMStatus.SENT)
        self.assertEqual(DiscordDM.objects.count(), 1)

    def test_reaction_reply_is_planned_and_recorded(self) -> None:
        outcome = self._send(self.user.discordId)
        assert outcome is not None
        self.assertEqual(outcome.status, DMStatus.SENT)
        row = MessageDelivery.objects.get()
        self.assertEqual(
            (row.message_key, row.status, row.dm_id),
            (REACHABILITY, DeliveryStatus.SENT, DiscordDM.objects.get().pk),
        )
        self.assertEqual(DiscordDM.objects.get().context["source"], "reaction")

    def test_reactor_without_account_still_gets_the_dm(self) -> None:
        outcome = self._send("123456789012345999")
        assert outcome is not None
        self.assertEqual(outcome.status, DMStatus.SENT)
        self.assertFalse(MessageDelivery.objects.exists())
        self.assertEqual(DiscordDM.objects.count(), 1)


class GatewayLedgerRegressionTests(SimpleTestCase):
    """Ported from discordbot.tests.test_signup_responses: the real gateway sender."""

    def test_thinking_defer_then_dm_then_delete_placeholder(self) -> None:
        """Without ``thinking=True`` deleting the placeholder deletes the signup post."""
        granted = ClaimResult(
            id=7, granted=True, status=DMStatus.PENDING, attempts=1, created=True
        )
        interaction = _interaction()
        channel = _dm_channel()
        interaction.user.create_dm.return_value = channel
        with (
            mock.patch("discordbot.dm.gateway.claim_dm", return_value=granted),
            mock.patch("discordbot.dm.gateway.mark_dm_sending", return_value=True),
            mock.patch("discordbot.dm.gateway.finalize_dm", return_value=True),
            mock.patch.object(mod, "plan_deliveries_remote", return_value=_plan()),
            mock.patch.object(mod, "record_results_remote") as record,
        ):
            channel_used = async_to_sync(reply_to_member)(
                interaction, RECEIPT, event=EVENT, result="signed_up", content="hi"
            )
        interaction.response.defer.assert_awaited_once_with(
            ephemeral=True, thinking=True
        )
        channel.send.assert_awaited_once()
        interaction.delete_original_response.assert_awaited_once()
        self.assertEqual(channel_used, ResponseChannel.DM)
        [body] = record.call_args.args[0]
        self.assertEqual((body.status, body.dm_id), (DeliveryStatus.SENT, 7))
