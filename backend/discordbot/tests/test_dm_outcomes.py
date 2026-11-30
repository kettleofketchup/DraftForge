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

    def _started_send(self, key: str = "expired") -> int:
        result = dm_ledger.claim(replace(self.req, idempotency_key=key), now=self.now)
        self.assertTrue(
            dm_ledger.mark_sending(
                result.id, claim_token=self.req.claim_token, now=self.now
            )
        )
        return result.id

    def test_expire_only_old_send_started_pending(self) -> None:
        old_id = self._started_send("old")
        boundary = self.now + timedelta(seconds=1800)
        self.assertEqual(dm_ledger.DM_SEND_ABANDONED_S, 1800)
        self.assertEqual(dm_ledger.expire_stuck_sending(now=boundary), 0)
        young_id = dm_ledger.claim(
            replace(self.req, idempotency_key="young"), now=boundary
        ).id
        dm_ledger.mark_sending(young_id, claim_token=self.req.claim_token, now=boundary)
        pending_id = dm_ledger.claim(
            replace(self.req, idempotency_key="not-started"), now=self.now
        ).id
        sent_id = self._started_send("already-sent")
        dm_ledger.finalize(
            sent_id,
            DMFinal(status=DMStatus.SENT),
            claim_token=self.req.claim_token,
            now=self.now,
        )
        expired_at = boundary + timedelta(microseconds=1)
        self.assertEqual(dm_ledger.expire_stuck_sending(now=expired_at), 1)
        row = DiscordDM.objects.get(pk=old_id)
        self.assertEqual(
            (row.status, row.error, row.finished_at),
            (DMStatus.UNKNOWN, "send_unconfirmed", expired_at),
        )
        self.assertIsNone(row.sent_at)
        self.assertFalse(row.retryable)
        self.assertEqual(row.send_started_at, self.now)
        self.assertEqual(row.claim_token, self.req.claim_token)
        self.assertEqual(DiscordDM.objects.get(pk=young_id).status, DMStatus.PENDING)
        self.assertEqual(DiscordDM.objects.get(pk=pending_id).status, DMStatus.PENDING)
        self.assertEqual(DiscordDM.objects.get(pk=sent_id).status, DMStatus.SENT)
        outcome = DiscordDMOutcome.objects.get(dm_id=old_id)
        self.assertEqual((outcome.status, outcome.sequence), (DMStatus.UNKNOWN, 4))
        self.assertFalse(
            dm_ledger.claim(
                replace(self.req, idempotency_key="old", claim_token="new"),
                now=expired_at,
            ).granted
        )
        self.assertFalse(
            dm_ledger.mark_sending(
                old_id, claim_token=self.req.claim_token, now=expired_at
            )
        )

    def test_expired_late_click_orders_after_unknown(self) -> None:
        dm_id = self._started_send()
        later = self.now + timedelta(seconds=1801)
        dm_ledger.expire_stuck_sending(now=later)
        for _ in range(2):
            row = dm_ledger.attach_on_click(
                dm_id,
                discord_user_id="12345",
                discord_channel_id="channel",
                discord_message_id="message",
                now=later,
            )
            self.assertEqual(row.status, DMStatus.SENT)
            self.assertEqual(row.sent_at, later)
        self.assertEqual(
            list(
                DiscordDMOutcome.objects.filter(dm_id=dm_id)
                .order_by("sequence")
                .values_list("sequence", "status")
            ),
            [(4, "unknown"), (5, "sent")],
        )
        with self.assertRaises(dm_ledger.LedgerConflict):
            dm_ledger.finalize(
                dm_id,
                DMFinal(status=DMStatus.FAILED),
                claim_token=self.req.claim_token,
                now=later,
            )

    def test_expired_late_finalize_accepted_once(self) -> None:
        for status in (DMStatus.SENT, DMStatus.FAILED):
            with self.subTest(status=status):
                dm_id = self._started_send(status)
                later = self.now + timedelta(seconds=1801)
                dm_ledger.expire_stuck_sending(now=later)
                final = DMFinal(status=status, error_class="pre_send")
                with self.assertRaises(dm_ledger.LedgerConflict):
                    dm_ledger.finalize(dm_id, final, claim_token="wrong", now=later)
                for _ in range(2):
                    row = dm_ledger.finalize(
                        dm_id, final, claim_token=self.req.claim_token, now=later
                    )
                    self.assertEqual(row.status, status)
                    self.assertFalse(row.retryable)
                conflict = DMStatus.FAILED if status == DMStatus.SENT else DMStatus.SENT
                with self.assertRaises(dm_ledger.LedgerConflict):
                    dm_ledger.finalize(
                        dm_id,
                        DMFinal(status=conflict),
                        claim_token=self.req.claim_token,
                        now=later,
                    )
                self.assertEqual(
                    list(
                        DiscordDMOutcome.objects.filter(dm_id=dm_id)
                        .order_by("sequence")
                        .values_list("sequence", flat=True)
                    ),
                    [4, 5],
                )
                self.assertFalse(
                    dm_ledger.claim(
                        replace(self.req, idempotency_key=status, claim_token="new"),
                        now=later,
                    ).granted
                )

    def test_expiry_is_bounded_and_idempotent(self) -> None:
        ids = [self._started_send(str(i)) for i in range(3)]
        later = self.now + timedelta(seconds=1801)
        for limit in (0, -1):
            self.assertEqual(dm_ledger.expire_stuck_sending(now=later, limit=limit), 0)
        self.assertEqual(dm_ledger.expire_stuck_sending(now=later, limit=2), 2)
        self.assertEqual(DiscordDM.objects.get(pk=ids[-1]).status, DMStatus.PENDING)
        self.assertEqual(dm_ledger.expire_stuck_sending(now=later, limit=2), 1)
        self.assertEqual(dm_ledger.expire_stuck_sending(now=later, limit=2), 0)
        self.assertEqual(DiscordDMOutcome.objects.count(), 3)

    def test_expiry_and_late_confirmation_rollback(self) -> None:
        dm_id = self._started_send()
        later = self.now + timedelta(seconds=1801)
        with self.assertRaises(RuntimeError), transaction.atomic():
            dm_ledger.expire_stuck_sending(now=later)
            raise RuntimeError("rollback")
        self.assertEqual(DiscordDM.objects.get(pk=dm_id).status, DMStatus.PENDING)
        self.assertFalse(DiscordDMOutcome.objects.exists())
        dm_ledger.expire_stuck_sending(now=later)
        with self.assertRaises(RuntimeError), transaction.atomic():
            dm_ledger.finalize(
                dm_id,
                DMFinal(status=DMStatus.SENT),
                claim_token=self.req.claim_token,
                now=later,
            )
            raise RuntimeError("rollback")
        self.assertEqual(DiscordDM.objects.get(pk=dm_id).status, DMStatus.UNKNOWN)
        self.assertEqual(DiscordDMOutcome.objects.count(), 1)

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
