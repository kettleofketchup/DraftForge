from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from discordbot.dm import ledger as dm_ledger
from discordbot.dm.context import validate_context
from discordbot.dm.ledger import DMClaim
from discordbot.models import DiscordDM, DMKind, DMSubject

KIND = DMKind.SIGNUP_CONFIRMATION
ATTEMPT = "0b6f0b52-2a43-4b8e-9d71-8a1f2a9f9c11"
MESSAGE = "123456789012345678"


def reaction(result: str = "refused", **extra: object) -> dict[str, object]:
    return {
        "result": result,
        "source": "reaction",
        "source_message_id": MESSAGE,
        "attempt_id": ATTEMPT,
        **extra,
    }


class SignupConfirmationContextTests(SimpleTestCase):
    def test_legacy_interaction_results_normalize_unchanged(self) -> None:
        for result in ("signed_up", "tentative", "declined", "screenshot_saved"):
            with self.subTest(result=result):
                data = {"result": result, "interaction_id": 42}
                self.assertEqual(validate_context(KIND, data), data)

    def test_interaction_refusal(self) -> None:
        data = {"result": "refused", "interaction_id": "42"}
        self.assertEqual(validate_context(KIND, data), data)

    def test_reaction_refusal_and_pending(self) -> None:
        for result in ("refused", "signed_up"):
            with self.subTest(result=result):
                self.assertEqual(
                    validate_context(KIND, reaction(result)), reaction(result)
                )

    def test_web_source(self) -> None:
        data = {"result": "signed_up", "source": "web", "attempt_id": ATTEMPT}
        self.assertEqual(validate_context(KIND, data), data)
        for bad in (
            {**data, "attempt_id": None},
            {**data, "source_message_id": MESSAGE},
            {**data, "interaction_id": 1},
            {**data, "attempt_id": "nope"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_context(KIND, bad)

    def test_invalid_contexts_rejected(self) -> None:
        bad: list[dict[str, object]] = [
            {"result": "refused"},
            {"result": "refused", "source": "interaction", "interaction_id": None},
            {"result": "refused", "interaction_id": 1, "attempt_id": ATTEMPT},
            {"result": "refused", "source": "reaction", "attempt_id": ATTEMPT},
            {"result": "refused", "source": "reaction", "source_message_id": MESSAGE},
            reaction(attempt_id="not-a-uuid"),
            reaction(source_message_id="12ab"),
            reaction(interaction_id=1),
            reaction(source="webhook"),
            reaction(result="pending_approval"),
            reaction(reasons=[{"code": "x"}]),
            {"result": "refused", "interaction_id": 1, "message": "secret"},
        ]
        for data in bad:
            with self.subTest(data=data), self.assertRaises(ValueError):
                validate_context(KIND, data)


class SignupConfirmationLedgerTests(TestCase):
    def _claim(self, key: str, token: str, context: dict[str, object]):
        return dm_ledger.claim(
            DMClaim(
                kind=KIND,
                idempotency_key=key,
                claim_token=token,
                discord_user_id="1001",
                subject_type=DMSubject.EVENT,
                subject_id=None,
                context=context,
            ),
            now=timezone.now(),
        )

    def test_interaction_refusal_claim_persists_context(self) -> None:
        context = {"result": "refused", "interaction_id": 99}
        first = self._claim("signup_confirmation:99", "99", context)
        self.assertTrue(first.granted)
        self.assertEqual(DiscordDM.objects.get(pk=first.id).context, context)
        again = self._claim("signup_confirmation:99", "other", context)
        self.assertFalse(again.granted)
        self.assertEqual(DiscordDM.objects.count(), 1)

    def test_reaction_contexts_persist_without_interaction_id(self) -> None:
        for result in ("refused", "signed_up"):
            with self.subTest(result=result):
                key = f"reaction:{result}"
                claim = self._claim(key, "tok", reaction(result))
                stored = DiscordDM.objects.get(pk=claim.id).context
                self.assertEqual(stored, reaction(result))
                self.assertNotIn("interaction_id", stored)

    def test_invalid_context_creates_no_row(self) -> None:
        with self.assertRaises(ValueError):
            self._claim("bad", "tok", reaction(attempt_id="nope"))
        self.assertFalse(DiscordDM.objects.exists())
