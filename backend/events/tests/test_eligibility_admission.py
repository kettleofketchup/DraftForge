from itertools import product
from unittest.mock import patch

from django.db import IntegrityError
from structlog import configure, get_config
from structlog.contextvars import bound_contextvars, merge_contextvars
from structlog.testing import capture_logs

from app.models import CustomUser
from events.constants import Commitment, EventState, SignupStatus
from events.eligibility_contract.reasons import (
    EligibilityResult,
    Reason,
    ReasonCode,
    Severity,
)
from events.models import Event, EventSignup, SignupLedgerEntry
from events.signups import admission
from events.signups.lifecycle import (
    create_tentative_signup,
    process_rsvp,
    staff_add_signup,
)
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase


class PublicAdmissionTests(EventTestCase):
    def attempt(
        self, event: Event, user: CustomUser, intent: Commitment
    ) -> EventSignup:
        if intent == Commitment.MAYBE:
            return create_tentative_signup(event, user, actor=SYSTEM)
        return process_rsvp(event, user, actor=SYSTEM)

    def test_policy_matrix(self) -> None:
        for intent, handling, auto, confirm, missing, full in product(
            Commitment,
            ("pending_approval", "refuse"),
            (False, True),
            (False, True),
            (False, True),
            (False, True),
        ):
            with self.subTest(
                intent=intent,
                handling=handling,
                auto=auto,
                confirm=confirm,
                missing=missing,
                full=full,
            ):
                event = self.make_event(
                    ineligible_signup_handling=handling,
                    auto_approve=auto,
                    auto_confirm=confirm,
                    require_steam_id=missing,
                    max_players=1 if full else 0,
                )
                if full:
                    EventSignup.objects.create(
                        event=event, user=self.admin, status=SignupStatus.CONFIRMED
                    )
                user = self.make_user()
                if missing and handling == "refuse":
                    before = SignupLedgerEntry.objects.count()
                    with (
                        self.captureOnCommitCallbacks(execute=True),
                        patch("events.discord.notify_signup_changed") as notify,
                    ):
                        with self.assertRaises(admission.SignupRefused) as caught:
                            self.attempt(event, user, intent)
                    self.assertEqual(
                        caught.exception.result.codes, ["steam_id_missing"]
                    )
                    self.assertIsNotNone(caught.exception.result.reasons[0].fix)
                    self.assertFalse(
                        EventSignup.objects.filter(event=event, user=user).exists()
                    )
                    self.assertEqual(SignupLedgerEntry.objects.count(), before)
                    notify.assert_not_called()
                    continue
                signup = self.attempt(event, user, intent)
                expected = (
                    "tentative"
                    if intent == Commitment.MAYBE
                    else "waitlisted"
                    if full
                    else "rsvp"
                    if not auto
                    else "pending_approval"
                    if missing
                    else "confirmed"
                    if confirm
                    else "approved"
                )
                self.assertEqual(signup.status, expected)
                self.assertEqual(
                    signup.unmet_requirements,
                    ["steam_id_missing"]
                    if missing and intent == Commitment.MAIN
                    else [],
                )

    def test_collects_all_reasons_in_stable_order_without_writes(self) -> None:
        event = self.make_event(
            state=EventState.UPCOMING,
            allow_user_signups=False,
            require_steam_id=True,
            require_profile_complete=True,
        )
        user = self.make_user()
        existing = EventSignup.objects.create(
            event=event, user=user, status=SignupStatus.DROPPED
        )
        before = (
            existing.status,
            existing.signed_up_at,
            SignupLedgerEntry.objects.count(),
        )
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        self.assertEqual(
            caught.exception.result.codes,
            [
                "event_not_accepting_signups",
                "user_signups_disabled",
                "steam_id_missing",
                "profile_incomplete",
                "signup_dropped",
            ],
        )
        existing.refresh_from_db()
        self.assertEqual(
            (existing.status, existing.signed_up_at, SignupLedgerEntry.objects.count()),
            before,
        )

    def test_return_and_duplicate_matrix(self) -> None:
        for intent, status in product(Commitment, SignupStatus):
            with self.subTest(intent=intent, status=status):
                event = self.make_event()
                user = self.make_user()
                existing = EventSignup.objects.create(
                    event=event, user=user, status=status
                )
                refused = status == SignupStatus.DROPPED or (
                    status == SignupStatus.TENTATIVE
                    if intent == Commitment.MAYBE
                    else status
                    not in {
                        SignupStatus.CANCELLED,
                        SignupStatus.REJECTED,
                        SignupStatus.TENTATIVE,
                    }
                )
                if refused:
                    with self.assertRaises(admission.SignupRefused) as caught:
                        self.attempt(event, user, intent)
                    self.assertEqual(
                        caught.exception.result.codes,
                        [
                            "signup_dropped"
                            if status == SignupStatus.DROPPED
                            else "already_signed_up"
                        ],
                    )
                else:
                    signup = self.attempt(event, user, intent)
                    self.assertEqual(signup.pk, existing.pk)
                    self.assertEqual(
                        signup.status,
                        "tentative" if intent == Commitment.MAYBE else "approved",
                    )

    def test_evaluates_once_and_persists_identical_result(self) -> None:
        event = self.make_event(require_steam_id=True)
        user = self.make_user()
        original = admission.evaluate_signup
        with (
            patch.object(admission, "evaluate_signup", wraps=original) as evaluate,
            patch("events.signups.lifecycle.evaluate_signup", wraps=original) as legacy,
        ):
            signup = process_rsvp(event, user, actor=SYSTEM)
        self.assertEqual(evaluate.call_count + legacy.call_count, 1)
        self.assertEqual(signup.unmet_requirements, ["steam_id_missing"])
        self.assertEqual(signup.eligibility_reasons[0]["fix"]["kind"], "link_steam")
        self.assertEqual(
            signup.eligibility_reasons[0]["fixes"][0],
            signup.eligibility_reasons[0]["fix"],
        )

    def test_fresh_event_and_profile_override_stale_objects(self) -> None:
        event = self.make_event(
            require_steam_id=True, ineligible_signup_handling="refuse"
        )
        user = self.make_user()
        self.assertIsNone(user.steamid)
        CustomUser.objects.filter(pk=user.pk).update(steamid=76561198000123456)
        signup = process_rsvp(event, user, actor=SYSTEM)
        self.assertEqual(signup.status, SignupStatus.APPROVED)
        Event.objects.filter(pk=event.pk).update(allow_user_signups=False)
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, self.make_user(), actor=SYSTEM)
        self.assertEqual(caught.exception.result.codes[:1], ["user_signups_disabled"])

    def test_preview_is_read_only_and_does_not_log_refusal(self) -> None:
        event = self.make_event(
            require_steam_id=True, ineligible_signup_handling="refuse"
        )
        user = self.make_user()
        with capture_logs() as logs:
            decision = admission.decide_signup(
                event, user, intent=Commitment.MAIN, existing=None
            )
        self.assertFalse(decision.admissible)
        self.assertTrue(decision.result.admissible)
        self.assertEqual(decision.result.codes, ["steam_id_missing"])
        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())
        self.assertFalse(any(row["event"] == "signup_refused" for row in logs))

    def test_block_refuses_both_intents_and_policy_modes_with_all_codes(self) -> None:
        reasons = EligibilityResult(
            (
                Reason(
                    ReasonCode.CONDUCT_BELOW_THRESHOLD,
                    Severity.BLOCK,
                    "conduct",
                    "Private reason",
                ),
                Reason(
                    ReasonCode.MMR_UNVERIFIED,
                    Severity.NEEDS_APPROVAL,
                    "mmr",
                    "Unverified",
                ),
                Reason(
                    ReasonCode.CONDUCT_BELOW_THRESHOLD,
                    Severity.BLOCK,
                    "conduct",
                    "Duplicate",
                ),
            )
        )
        for intent, handling in product(Commitment, ("pending_approval", "refuse")):
            event = self.make_event(ineligible_signup_handling=handling)
            with patch.object(admission, "evaluate_signup", return_value=reasons):
                with self.assertRaises(admission.SignupRefused) as caught:
                    self.attempt(event, self.make_user(), intent)
            self.assertEqual(
                caught.exception.result.codes,
                ["conduct_below_threshold", "mmr_unverified"],
            )

    def test_refusal_log_is_once_and_contains_only_safe_fields(self) -> None:
        event = self.make_event(
            require_steam_id=True, ineligible_signup_handling="refuse"
        )
        user = self.make_user()
        actor = type(SYSTEM).system(correlation_id="attempt-501")
        with bound_contextvars(request_id="request-501"), capture_logs() as logs:
            configure(processors=[merge_contextvars, *get_config()["processors"]])
            with self.assertRaises(admission.SignupRefused):
                process_rsvp(event, user, actor=actor)
        refused = [row for row in logs if row["event"] == "signup_refused"]
        self.assertEqual(len(refused), 1)
        for key, value in {
            "system": "events",
            "subsystem": "eligibility",
            "codes": ["steam_id_missing"],
            "means": "system",
            "intent": "main",
            "event_id": event.pk,
            "user_id": user.pk,
            "correlation_id": "attempt-501",
            "request_id": "request-501",
        }.items():
            self.assertEqual(refused[0][key], value)
        self.assertFalse(
            {"reasons", "message", "params", "fixes", "profile", "steamid", "username"}
            & refused[0].keys()
        )

    def test_staff_bypasses_public_refuse_policy(self) -> None:
        event = self.make_event(
            ineligible_signup_handling="refuse", require_steam_id=True
        )
        signup = staff_add_signup(
            event,
            self.make_user(),
            actor=SYSTEM,
            acknowledged_codes=["steam_id_missing"],
            reason="Adds it at check-in",
        )
        self.assertEqual(signup.status, SignupStatus.APPROVED)
        self.assertEqual(signup.unmet_requirements, ["steam_id_missing"])

    def test_known_signup_unique_conflict_is_a_refusal_after_savepoint_rollback(
        self,
    ) -> None:
        event = self.make_event()
        user = self.make_user()
        existing = EventSignup.objects.create(
            event=event, user=user, status=SignupStatus.APPROVED
        )
        original = admission._existing
        with (
            patch.object(
                admission, "_existing", side_effect=[None, original(event, user)]
            ),
            self.captureOnCommitCallbacks(execute=True),
            patch("events.discord.notify_signup_changed") as notify,
        ):
            with self.assertRaises(admission.SignupRefused) as caught:
                process_rsvp(event, user, actor=SYSTEM)
        self.assertEqual(caught.exception.result.codes, ["already_signed_up"])
        self.assertEqual(
            EventSignup.objects.get(event=event, user=user).pk, existing.pk
        )
        self.assertFalse(SignupLedgerEntry.objects.filter(event=event).exists())
        notify.assert_not_called()

    def test_unrelated_integrity_error_is_not_a_refusal(self) -> None:
        event = self.make_event()
        with patch(
            "events.signups.creation._record_leaf",
            side_effect=IntegrityError("ledger failed"),
        ):
            with self.assertRaisesMessage(IntegrityError, "ledger failed"):
                process_rsvp(event, self.make_user(), actor=SYSTEM)
        self.assertFalse(EventSignup.objects.filter(event=event).exists())
