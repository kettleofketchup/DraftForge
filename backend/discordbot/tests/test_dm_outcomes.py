from dataclasses import replace
from datetime import timedelta
from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from discordbot import dm_ledger
from discordbot.dm_ledger import DMClaim, DMFinal
from discordbot.models import DiscordDM, DiscordDMOutcome, DMKind, DMStatus, DMSubject
from discordbot.signals import dm_outcome_recorded
from events.models import Event
from org.models import Organization
from tournament.models import Tournament


class DMOutcomeTests(TestCase):
    def setUp(self) -> None:
        self.now = timezone.now()
        self.org = Organization.objects.create(name="Journal org")
        self.user = CustomUser.objects.create(username="journal", discordId="12345")
        self.event = Event.objects.create(
            name="Journal event",
            organization=self.org,
            scheduled_at=self.now,
            created_by=self.user,
        )
        self.req = DMClaim(
            kind=DMKind.SIGNUP_REMINDER,
            idempotency_key="journal",
            claim_token="secret-token",
            discord_user_id="12345",
            recipient_user_id=self.user.pk,
            organization_id=self.org.pk,
            subject_type=DMSubject.EVENT,
            subject_id=self.event.pk,
            context={"discord_event_id": 55, "repeater_id": 99},
        )

    def test_outcome_once_per_status_transition(self) -> None:
        result = dm_ledger.claim(self.req, now=self.now)
        self.assertFalse(DiscordDMOutcome.objects.exists())
        failed = DMFinal(status=DMStatus.FAILED, error_class="pre_send")
        dm_ledger.finalize(
            result.id, failed, claim_token=self.req.claim_token, now=self.now
        )
        dm_ledger.finalize(
            result.id, failed, claim_token=self.req.claim_token, now=self.now
        )
        first = DiscordDMOutcome.objects.get()
        self.assertEqual(
            (first.attempt, first.sequence, first.status), (1, 5, "failed")
        )
        reclaimed = dm_ledger.claim(
            replace(
                self.req, claim_token="next", initial_status=DMStatus.SKIPPED_DISABLED
            ),
            now=self.now,
        )
        self.assertTrue(reclaimed.granted)
        self.assertEqual(
            list(
                DiscordDMOutcome.objects.order_by("sequence").values_list(
                    "sequence", flat=True
                )
            ),
            [5, 8],
        )
        skipped = dm_ledger.claim(
            replace(
                self.req,
                idempotency_key="skip",
                initial_status=DMStatus.SKIPPED_TEST_MODE,
            ),
            now=self.now,
        )
        self.assertEqual(DiscordDMOutcome.objects.get(dm_id=skipped.id).sequence, 5)
        clicked = dm_ledger.claim(
            replace(self.req, idempotency_key="click"), now=self.now
        )
        for _ in range(2):
            dm_ledger.attach_on_click(
                clicked.id,
                discord_user_id="12345",
                discord_channel_id="channel",
                discord_message_id="message",
                now=self.now,
            )
        self.assertEqual(DiscordDMOutcome.objects.filter(dm_id=clicked.id).count(), 1)
        unknown = dm_ledger.claim(
            replace(self.req, idempotency_key="unknown"), now=self.now
        )
        dm_ledger.finalize(
            unknown.id,
            DMFinal(status=DMStatus.UNKNOWN),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        self.assertEqual(DiscordDMOutcome.objects.get(dm_id=unknown.id).sequence, 4)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DiscordDMOutcome.objects.create(
                dm_id=unknown.id,
                sequence=4,
                status="unknown",
                attempt=1,
                recorded_at=self.now,
                snapshot={},
            )

    def test_outcome_scope_fails_closed(self) -> None:
        other = Organization.objects.create(name="Other journal org")
        unowned = Tournament.objects.create(
            name="Unowned tournament", date_played=self.now.date()
        )
        cases = [
            {"subject_type": None, "subject_id": None},
            {"subject_id": self.event.pk + 10000},
            {"subject_type": DMSubject.TOURNAMENT, "subject_id": unowned.pk},
            {"organization_id": other.pk},
            {"discord_user_id": "not-the-recipient"},
            {"discord_user_id": "", "recipient_user_id": None},
        ]
        for i, changes in enumerate(cases):
            with self.subTest(changes=changes):
                result = dm_ledger.claim(
                    replace(self.req, idempotency_key=f"scope-{i}", **changes),
                    now=self.now,
                )
                dm_ledger.finalize(
                    result.id,
                    DMFinal(status=DMStatus.SENT),
                    claim_token=self.req.claim_token,
                    now=self.now,
                )
                outcome = DiscordDMOutcome.objects.get(dm_id=result.id)
                if i < 4:
                    self.assertIsNone(outcome.verified_organization_id)
                else:
                    self.assertIsNone(outcome.verified_recipient_id)

    def test_outcome_fails_closed_when_subject_deleted_before_outcome(self) -> None:
        result = dm_ledger.claim(self.req, now=self.now)
        Event.objects.filter(pk=self.event.pk).delete()
        dm_ledger.finalize(
            result.id,
            DMFinal(status=DMStatus.SENT),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        outcome = DiscordDMOutcome.objects.get(dm_id=result.id)
        self.assertIsNone(outcome.verified_organization_id)
        self.assertEqual(outcome.verified_recipient_id, self.user.pk)

    def test_outcome_freezes_address_and_context(self) -> None:
        result = dm_ledger.claim(self.req, now=self.now)
        dm_ledger.finalize(
            result.id,
            DMFinal(
                status=DMStatus.FAILED,
                error_class="pre_send",
                error="private URL",
                error_code=42,
                discord_channel_id="channel",
                discord_message_id="message",
            ),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        outcome = DiscordDMOutcome.objects.get()
        snapshot = outcome.snapshot.copy()
        self.assertEqual(outcome.verified_organization_id, self.org.pk)
        self.assertEqual(outcome.verified_recipient_id, self.user.pk)
        self.assertEqual(snapshot["discord_user_id"], "12345")
        self.assertEqual(snapshot["subject"]["event_id"], self.event.pk)
        self.assertEqual(snapshot["subject"]["discord_event_id"], 55)
        for secret in (
            "private URL",
            "secret-token",
            "message",
            "channel",
            "repeater_id",
        ):
            self.assertNotIn(secret, str(snapshot))
        self.user.discordId = "new-address"
        self.user.save(update_fields=["discordId"])
        dm_ledger.claim(
            replace(
                self.req, claim_token="retry", discord_user_id="new-address", context={}
            ),
            now=self.now,
        )
        outcome.refresh_from_db()
        self.assertEqual(outcome.snapshot, snapshot)

    def test_leadership_outcome_keeps_rater_anonymous(self) -> None:
        req = replace(
            self.req,
            kind=DMKind.LEADERSHIP_REVIEW,
            idempotency_key="leader",
            subject_type=DMSubject.CAPTAIN_SNAPSHOT,
            subject_id=1,
            context={"snapshot_id": 1, "part": 1, "parts": 1, "trait_ids": [3]},
            initial_status=DMStatus.SKIPPED_DISABLED,
        )
        result = dm_ledger.claim(req, now=self.now)
        outcome = DiscordDMOutcome.objects.get(dm_id=result.id)
        self.assertIsNone(outcome.verified_recipient_id)
        self.assertEqual(outcome.snapshot["discord_user_id"], "")
        self.assertNotIn("12345", str(outcome.snapshot))

    def test_recipient_relinked_before_finalize_is_not_verified(self) -> None:
        result = dm_ledger.claim(self.req, now=self.now)
        self.user.discordId = "relinked"
        self.user.save(update_fields=["discordId"])
        dm_ledger.finalize(
            result.id,
            DMFinal(status=DMStatus.SENT),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        outcome = DiscordDMOutcome.objects.get(dm_id=result.id)
        self.assertIsNone(outcome.verified_recipient_id)
        self.assertEqual(outcome.snapshot["discord_user_id"], "12345")

    def test_kind_specific_snapshot_is_allowlisted(self) -> None:
        cases = [
            (
                DMKind.TOURNAMENT_DRAFT_LINK,
                {"draft_id": 10, "activity": True},
                {"draft_id": 10, "herodraft_id": None, "activity": True},
            ),
            (
                DMKind.TOURNAMENT_HERODRAFT_LINK,
                {"draft_id": 11, "game_id": 12},
                {"draft_id": None, "herodraft_id": 11, "game_id": 12},
            ),
            (DMKind.LOBBY_INFO, {"side": "radiant"}, {"side": "radiant"}),
            (
                DMKind.SIGNUP_CONFIRMATION,
                {"result": "signed_up", "interaction_id": "secret-interaction"},
                {"signup_result": "signed_up"},
            ),
            (DMKind.TEST_NOTIFICATION, {}, {"signup_result": None}),
        ]
        for kind, context, expected in cases:
            with self.subTest(kind=kind):
                result = dm_ledger.claim(
                    replace(
                        self.req,
                        idempotency_key=kind,
                        kind=kind,
                        context=context,
                        initial_status=DMStatus.SKIPPED_DISABLED,
                    ),
                    now=self.now,
                )
                snapshot = DiscordDMOutcome.objects.get(dm_id=result.id).snapshot
                for key, value in expected.items():
                    self.assertEqual(snapshot["subject"][key], value)
                self.assertEqual(
                    set(snapshot),
                    {
                        "kind",
                        "status",
                        "attempt",
                        "created_at",
                        "sent_at",
                        "finished_at",
                        "error_code",
                        "has_components",
                        "discord_user_id",
                        "subject",
                    },
                )
                self.assertNotIn("secret-interaction", str(snapshot))

    def test_stale_claim_to_skip_journals_without_wakeup(self) -> None:
        result = dm_ledger.claim(self.req, now=self.now)
        with self.captureOnCommitCallbacks() as callbacks:
            reclaimed = dm_ledger.claim(
                replace(
                    self.req,
                    claim_token="stale",
                    initial_status=DMStatus.SKIPPED_DISABLED,
                ),
                now=self.now + timedelta(seconds=dm_ledger.DM_STALE_CLAIM_S + 1),
            )
        self.assertTrue(reclaimed.granted)
        self.assertEqual(callbacks, [])
        self.assertEqual(DiscordDMOutcome.objects.get(dm_id=result.id).sequence, 8)

    def test_outcome_rollback(self) -> None:
        def receive(
            sender: object,
            *,
            row: DiscordDM,
            outcome: DiscordDMOutcome,
            **kwargs: object,
        ) -> None:
            Organization.objects.create(name=f"Derived {outcome.pk}")

        dm_outcome_recorded.connect(receive, weak=False)
        try:
            with self.assertRaises(RuntimeError), transaction.atomic():
                dm_ledger.claim(
                    replace(self.req, initial_status=DMStatus.SKIPPED_DISABLED),
                    now=self.now,
                )
                self.assertEqual(DiscordDMOutcome.objects.count(), 1)
                self.assertTrue(
                    Organization.objects.filter(name__startswith="Derived").exists()
                )
                raise RuntimeError("rollback")
            self.assertFalse(DiscordDM.objects.exists())
            self.assertFalse(DiscordDMOutcome.objects.exists())
            self.assertFalse(
                Organization.objects.filter(name__startswith="Derived").exists()
            )
        finally:
            dm_outcome_recorded.disconnect(receive)
        with patch(
            "discordbot.dm_ledger._record_outcome",
            side_effect=IntegrityError("journal"),
        ):
            with self.assertRaises(IntegrityError):
                dm_ledger.claim(
                    replace(self.req, initial_status=DMStatus.SKIPPED_DISABLED),
                    now=self.now,
                )
        self.assertFalse(DiscordDM.objects.exists())

    def test_non_status_mutations_do_not_journal(self) -> None:
        result = dm_ledger.claim(self.req, now=self.now)
        dm_ledger.mark_sending(
            result.id, claim_token=self.req.claim_token, now=self.now
        )
        self.assertFalse(DiscordDMOutcome.objects.exists())
        dm_ledger.finalize(
            result.id,
            DMFinal(status=DMStatus.SENT, discord_message_id="clickable"),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        dm_ledger.record_click(
            discord_message_id="clickable", discord_user_id="12345", now=self.now
        )
        dm_ledger.scrub_rater(discord_user_id="12345", now=self.now)
        self.assertEqual(DiscordDMOutcome.objects.count(), 1)
        dm_ledger.attach_on_click(
            result.id,
            discord_user_id="12345",
            discord_channel_id="channel",
            discord_message_id="clickable",
            now=self.now,
        )
        self.assertEqual(DiscordDMOutcome.objects.count(), 1)

    def test_mark_and_purge_only_reconciled_outcomes(self) -> None:
        for i in range(3):
            dm_ledger.claim(
                replace(
                    self.req,
                    idempotency_key=f"purge-{i}",
                    initial_status=DMStatus.SKIPPED_DISABLED,
                ),
                now=self.now,
            )
        ids = list(DiscordDMOutcome.objects.order_by("pk").values_list("pk", flat=True))
        self.assertEqual(dm_ledger.mark_outcomes_reconciled(ids[:2], now=self.now), 2)
        self.assertEqual(
            dm_ledger.mark_outcomes_reconciled(
                ids[:2], now=self.now + timedelta(days=1)
            ),
            0,
        )
        self.assertEqual(
            dm_ledger.purge_reconciled_outcomes(
                before=self.now + timedelta(seconds=1), limit=1
            ),
            1,
        )
        self.assertEqual(
            dm_ledger.purge_reconciled_outcomes(
                before=self.now + timedelta(seconds=1), limit=10
            ),
            1,
        )
        self.assertEqual(
            list(DiscordDMOutcome.objects.values_list("pk", flat=True)), ids[2:]
        )
