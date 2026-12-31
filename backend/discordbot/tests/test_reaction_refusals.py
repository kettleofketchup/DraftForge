import asyncio
import itertools
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import discord
from asgiref.sync import async_to_sync
from django.test import TransactionTestCase, override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from common.internal_client import transport
from discordbot.bot.client import KettleBot
from discordbot.dm.context import validate_context
from discordbot.dm.send import DMOutcome
from discordbot.internal_client.bot_actions import reaction_signup
from discordbot.models import DiscordDM, DiscordMessageLog, DMKind, DMStatus, DMSubject
from discordbot.refusals import PENDING_TITLE, REFUSAL_TITLE
from discordbot.schemas import ReactionResponse
from discordbot.tests.ledger_bridge import ledger_bridge
from events.constants import Commitment, EventState
from events.discord import handle_reaction_signup
from events.models import EventSignup
from events.signups.admission import decide_signup
from events.tests.base import EventTestCase
from notifications.interaction import ReactionRecipient, reply_to_reaction
from notifications.signup_replies import event_fallback, reaction_reply

SITE = "https://site.example"
TOKEN = "reaction-token"
MESSAGE = "123456789012345678"
DISCORD_ID = "100000000000000001"
API = "https://discord.com/api/v10"


_message_ids = itertools.count(901)


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, Any]] = []

    def __call__(self, method: str, url: str, **kwargs: Any) -> MagicMock:
        self.calls.append((method, url, kwargs.get("json")))
        resp = MagicMock(status_code=200)
        resp.json.return_value = (
            {"id": "900"}
            if url.endswith("/users/@me/channels")
            else {"id": str(next(_message_ids))}
        )
        return resp

    def message_bodies(self) -> list[Any]:
        return [b for m, u, b in self.calls if u.endswith("/messages")]


class _ReactionCase(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_settings(SITE_URL=SITE))
        self.event = self.make_event()
        DiscordMessageLog.objects.create(
            channel_id="1",
            embed_data={"title": "Test"},
            source="event_announcement",
            source_id=self.event.pk,
            discord_message_id=MESSAGE,
            success=True,
        )
        self.user.discordId = DISCORD_ID
        self.user.save()

    def react(self) -> ReactionResponse:
        return handle_reaction_signup(MESSAGE, DISCORD_ID, attempt_id=str(uuid4()))


class ReactionHandlerTests(_ReactionCase):
    def test_refusal_carries_the_admission_reasons(self) -> None:
        self.event.state = EventState.COMPLETED
        self.event.save()
        expected = decide_signup(
            self.event, self.user, intent=Commitment.MAIN, existing=None
        ).result
        result = self.react()
        self.assertFalse(result.success)
        self.assertEqual(
            (result.detail, result.action, result.event_id),
            ("signup_refused", "refused", self.event.pk),
        )
        self.assertEqual(
            [
                (r.code, r.message, [f.kind for f in r.fixes])
                for r in result.reasons or []
            ],
            [(r.code, r.message, [f.kind for f in r.fixes]) for r in expected.reasons],
        )
        assert result.event is not None
        self.assertEqual(result.event.url, f"{SITE}/events/{self.event.pk}")
        self.assertFalse(EventSignup.objects.filter(event=self.event).exists())

    def test_duplicate_is_a_refusal_with_reasons(self) -> None:
        self.react()
        result = self.react()
        self.assertEqual(result.action, "refused")
        self.assertEqual([r.code for r in result.reasons or []], ["already_signed_up"])

    def test_pending_success_carries_reasons(self) -> None:
        self.event.min_mmr = 3000
        self.event.save()
        result = self.react()
        self.assertTrue(result.success)
        self.assertEqual(result.detail, "pending_approval")
        self.assertTrue(result.reasons)

    def test_plain_success_has_no_reasons(self) -> None:
        result = self.react()
        self.assertTrue(result.success)
        self.assertIsNone(result.reasons)

    def test_legacy_and_identity_details_are_unchanged(self) -> None:
        users = CustomUser.objects.count()
        unlinked = handle_reaction_signup(
            MESSAGE, "999999999999999999", attempt_id=str(uuid4())
        )
        self.assertEqual(unlinked, ReactionResponse(detail="user_not_linked"))
        self.assertEqual(CustomUser.objects.count(), users)
        other = handle_reaction_signup("1", DISCORD_ID, attempt_id=str(uuid4()))
        self.assertEqual(other, ReactionResponse(detail="not_event_message"))

    def test_missing_event_is_not_an_eligibility_claim(self) -> None:
        DiscordMessageLog.objects.create(
            channel_id="1",
            embed_data={},
            source="event_announcement",
            source_id=987654,
            discord_message_id="5",
            success=True,
        )
        result = handle_reaction_signup("5", DISCORD_ID, attempt_id=str(uuid4()))
        self.assertEqual(result, ReactionResponse(detail="event_not_found"))


class ReactionWireRoundTripTests(_ReactionCase):
    def _bridge(self) -> Any:
        client = APIClient()
        client.credentials(HTTP_X_INTERNAL_TOKEN=TOKEN)
        sent: list[dict[str, Any]] = []

        def _post(path: str, data: dict[str, Any]) -> Any:
            sent.append(data)
            resp = client.post(f"/api/internal{path}", data, format="json")
            out = MagicMock(ok=resp.status_code < 400, status_code=resp.status_code)
            out.json.return_value = resp.json()
            return out

        self.enterContext(override_settings(INTERNAL_SERVICE_TOKEN=TOKEN))
        self.enterContext(patch.object(transport, "post", side_effect=_post))
        return sent

    def test_refusal_survives_view_and_client(self) -> None:
        sent = self._bridge()
        self.event.state = EventState.COMPLETED
        self.event.save()
        attempt = str(uuid4())
        direct = handle_reaction_signup(MESSAGE, DISCORD_ID, attempt_id=attempt)
        result = reaction_signup(
            discord_message_id=MESSAGE, discord_user_id=DISCORD_ID, attempt_id=attempt
        )
        self.assertEqual(sent[-1]["attempt_id"], attempt)
        self.assertEqual(result, direct)
        self.assertEqual(result.action, "refused")
        self.assertTrue(all(r.fixes is not None for r in result.reasons or []))

    def test_malformed_backend_payload_is_unreachable(self) -> None:
        resp = MagicMock(ok=True)
        resp.json.return_value = {
            "success": False,
            "detail": "signup_refused",
            "action": "refused",
            "reasons": [{"code": "x", "severity": "brand_new", "rule": "r"}],
        }
        with patch.object(transport, "post", return_value=resp):
            result = reaction_signup(
                discord_message_id=MESSAGE,
                discord_user_id=DISCORD_ID,
                attempt_id=str(uuid4()),
            )
        self.assertEqual(result.detail, "internal_api_unreachable")

    def test_invalid_attempt_is_rejected(self) -> None:
        self._bridge()
        result = reaction_signup(
            discord_message_id=MESSAGE, discord_user_id=DISCORD_ID, attempt_id="nope"
        )
        self.assertEqual(result.detail, "internal_api_unreachable")
        self.assertFalse(EventSignup.objects.filter(event=self.event).exists())


def _refused_response(event_id: int = 42) -> ReactionResponse:
    return ReactionResponse.model_validate(
        {
            "success": False,
            "detail": "signup_refused",
            "action": "refused",
            "event_id": event_id,
            "event": {
                "event_id": event_id,
                "title": "Friday @everyone",
                "url": f"{SITE}/events/{event_id}",
            },
            "reasons": [
                {
                    "code": "steam_id_missing",
                    "severity": "block",
                    "rule": "require-steam",
                    "message": "Add your Steam ID <@&1>.",
                    "fixes": [{"kind": "link_steam", "url": f"{SITE}/edit-profile"}],
                }
            ],
        }
    )


class ReactionReplyTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_settings(SITE_URL=SITE))

    async def test_refusal_and_pending_choose_results(self) -> None:
        refused = reaction_reply(_refused_response())
        assert refused is not None
        self.assertEqual(refused[0], "refused")
        self.assertEqual(refused[1].embed.title, REFUSAL_TITLE)
        pending = _refused_response().model_copy(
            update={
                "success": True,
                "detail": "pending_approval",
                "action": "signed_up",
            }
        )
        choice = reaction_reply(pending)
        assert choice is not None
        self.assertEqual(choice[0], "signed_up")
        self.assertEqual(choice[1].embed.title, PENDING_TITLE)

    async def test_no_unsolicited_dm_for_ordinary_outcomes(self) -> None:
        for response in (
            ReactionResponse(success=True, detail="accepted", action="signed_up"),
            ReactionResponse(detail="not_event_message"),
            ReactionResponse(detail="user_not_linked"),
            ReactionResponse(detail="event_not_found"),
            ReactionResponse(detail="boom", action="error", event_id=1),
        ):
            with self.subTest(detail=response.detail):
                self.assertIsNone(reaction_reply(response))


@override_settings(TEST=False, SITE_URL=SITE, DISCORD_BOT_TOKEN="bot")
class ReactionSenderLedgerTests(TransactionTestCase):
    """The sender runs real context validation and the real ledger claim."""

    def _deliver(self, attempt: str, result: str, transport_stub: Any) -> DMOutcome:
        async def _go() -> DMOutcome:
            choice = reaction_reply(_refused_response())
            assert choice is not None and choice[1].embed is not None
            outcome = await reply_to_reaction(
                ReactionRecipient(DISCORD_ID, MESSAGE, attempt),
                event=event_fallback(42),
                result=result,  # type: ignore[arg-type]
                reply=choice[1],
            )
            assert outcome is not None
            return outcome

        with (
            ledger_bridge(),
            patch("discordbot.dm.send._rate_limited_request", transport_stub),
        ):
            return async_to_sync(_go)()

    def _send(self, attempt: str, result: str = "refused") -> tuple[DMOutcome, Any]:
        recorder = _Recorder()
        return self._deliver(attempt, result, recorder), recorder

    def test_refusal_claims_and_sends_privately(self) -> None:
        attempt = str(uuid4())
        outcome, recorder = self._send(attempt)
        self.assertEqual(outcome.status, DMStatus.SENT)
        row = DiscordDM.objects.get()
        self.assertEqual(row.kind, DMKind.SIGNUP_CONFIRMATION)
        self.assertEqual(row.subject_type, DMSubject.EVENT)
        self.assertEqual(row.idempotency_key, f"signup_confirmation:reaction:{attempt}")
        self.assertEqual(
            row.context,
            {
                "result": "refused",
                "source": "reaction",
                "source_message_id": MESSAGE,
                "attempt_id": attempt,
            },
        )
        self.assertEqual(recorder.calls[0][2], {"recipient_id": DISCORD_ID})
        (body,) = recorder.message_bodies()
        self.assertEqual(body["allowed_mentions"], {"parse": []})
        self.assertEqual(body["embeds"][0]["title"], REFUSAL_TITLE)
        self.assertNotIn("<@&1>", json.dumps(body))
        self.assertEqual(body["components"][0]["components"][0]["style"], 5)

    def test_same_attempt_is_deduplicated_and_new_attempt_is_not(self) -> None:
        attempt = str(uuid4())
        self._send(attempt)
        again, recorder = self._send(attempt)
        self.assertEqual(again.status, "duplicate")
        self.assertEqual(recorder.message_bodies(), [])
        later, _ = self._send(str(uuid4()))
        self.assertEqual(later.status, DMStatus.SENT)
        self.assertEqual(DiscordDM.objects.count(), 2)

    def test_pending_context_uses_signed_up_result(self) -> None:
        attempt = str(uuid4())
        self._send(attempt, result="signed_up")
        context = DiscordDM.objects.get().context
        self.assertEqual(context["result"], "signed_up")
        self.assertNotIn("interaction_id", context)
        self.assertEqual(validate_context(DMKind.SIGNUP_CONFIRMATION, context), context)

    def test_forbidden_dm_never_falls_back(self) -> None:
        def _forbidden(method: str, url: str, **kwargs: Any) -> MagicMock:
            resp = MagicMock(status_code=403)
            resp.json.return_value = {"code": 50007, "message": "Cannot send"}
            resp.text = json.dumps(resp.json.return_value)
            return resp

        outcome = self._deliver(str(uuid4()), "refused", _forbidden)
        self.assertNotEqual(outcome.status, DMStatus.SENT)


def _raw_event(user_id: int = 7, emoji: str = "✅") -> MagicMock:
    payload = MagicMock(spec=discord.RawReactionActionEvent)
    payload.user_id = user_id
    payload.message_id = int(MESSAGE)
    payload.emoji = emoji
    return payload


class GatewayReactionTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(override_settings(SITE_URL=SITE))
        self.bot = MagicMock(spec=KettleBot)
        self.bot.user = MagicMock(id=1)
        self.bot._send_reaction_feedback = (
            lambda *a, **k: KettleBot._send_reaction_feedback(self.bot, *a, **k)
        )
        self.bot._handle_rsvp = AsyncMock()

    def _react(self, response: ReactionResponse, **sender: Any) -> tuple[Any, Any]:
        with (
            patch(
                "discordbot.bot.client.reaction_signup", return_value=response
            ) as call,
            patch(
                "discordbot.bot.client.reply_to_reaction",
                new_callable=AsyncMock,
                **sender,
            ) as send,
        ):
            asyncio.run(KettleBot.on_raw_reaction_add(self.bot, _raw_event()))
        return call, send

    def test_refusal_is_sent_to_the_reacting_user_with_attempt(self) -> None:
        call, send = self._react(_refused_response())
        attempt = call.call_args.kwargs["attempt_id"]
        UUID(attempt)
        recipient = send.await_args.args[0]
        self.assertEqual(recipient, ReactionRecipient("7", MESSAGE, attempt))
        self.assertEqual(send.await_args.kwargs["result"], "refused")
        self.bot._handle_rsvp.assert_not_called()

    def test_each_raw_event_gets_a_new_attempt(self) -> None:
        first, _ = self._react(_refused_response())
        second, _ = self._react(_refused_response())
        self.assertNotEqual(
            first.call_args.kwargs["attempt_id"], second.call_args.kwargs["attempt_id"]
        )

    def test_signup_on_ready_check_event_gets_the_reachability_check(self) -> None:
        event = event_fallback(42).model_copy(
            update={"reachability_check": True, "confirmation_note": "mandatory"}
        )
        _, send = self._react(
            ReactionResponse(
                success=True,
                detail="approved",
                action="signed_up",
                event_id=42,
                event=event,
            )
        )
        kwargs = send.await_args.kwargs
        self.assertEqual((kwargs["result"], kwargs["event"]), ("signed_up", event))
        self.assertIn("mandatory", kwargs["reply"].content)

    def test_delivery_errors_never_escape_the_event_loop(self) -> None:
        _, send = self._react(_refused_response(), side_effect=RuntimeError("down"))
        send.assert_awaited_once()

    def test_ordinary_and_legacy_outcomes_send_nothing(self) -> None:
        _, send = self._react(ReactionResponse(success=True, detail="accepted"))
        send.assert_not_called()
        plain = ReactionResponse(
            success=True, detail="approved", event_id=42, event=event_fallback(42)
        )
        _, send = self._react(plain)
        send.assert_not_called()
        _, send = self._react(ReactionResponse(detail="not_event_message"))
        send.assert_not_called()
        self.bot._handle_rsvp.assert_awaited()
