from typing import Any
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from events.constants import ActorRole, Commitment, SignupMeans, SignupStatus
from events.models import Event, EventSignup, SignupLedgerEntry
from events.signups.admission import SignupRefused, admit_signup, decide_signup
from events.signups.ledger import SignupActor
from org.models import Organization, OrgUser
from tests.data.signup_refusals import (
    SIGNUP_REFUSALS_EVENTS,
    SIGNUP_REFUSALS_ORG,
    SIGNUP_REFUSALS_USERS,
)
from tests.populate.signup_refusals import (
    populate_signup_refusals_data,
    signup_refusals_test_data,
)
from tests.test_signup_refusals import reset_signup_refusals, signup_refusals_data


def _codes(scenario: dict[str, int]) -> list[str]:
    event = Event.objects.nocache().get(pk=scenario["event_pk"])
    user = CustomUser.objects.get(pk=scenario["user_pk"])
    result = decide_signup(event, user, intent=Commitment.MAIN, existing=None).result
    return [str(r.code) for r in result.reasons]


class SignupRefusalsPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_signup_refusals_data(force=True)
        populate_signup_refusals_data(force=True)
        self.data: dict[str, Any] = signup_refusals_test_data()
        self.scenarios: dict[str, dict[str, int]] = self.data["scenarios"]

    def test_reruns_keep_one_copy_of_each_entity(self) -> None:
        populate_signup_refusals_data()
        events = Event.objects.nocache().filter(organization_id=SIGNUP_REFUSALS_ORG.pk)
        self.assertEqual(
            sorted(events.values_list("name", flat=True)),
            sorted(SIGNUP_REFUSALS_EVENTS),
        )
        self.assertEqual(
            CustomUser.objects.filter(
                pk__in=[u.pk for u in SIGNUP_REFUSALS_USERS]
            ).count(),
            len(SIGNUP_REFUSALS_USERS),
        )
        self.assertEqual(
            Organization.objects.filter(pk=SIGNUP_REFUSALS_ORG.pk).count(), 1
        )
        self.assertFalse(EventSignup.objects.filter(event__in=events).exists())
        self.assertFalse(SignupLedgerEntry.objects.filter(event__in=events).exists())
        self.assertFalse(
            OrgUser.objects.filter(
                organization_id=SIGNUP_REFUSALS_ORG.pk,
                user_id=self.scenarios["members_only"]["user_pk"],
            ).exists()
        )

    def test_scenarios_produce_the_intended_reasons(self) -> None:
        self.assertEqual(
            sorted(_codes(self.scenarios["multi"])),
            ["below_min_mmr", "mmr_unverified", "profile_incomplete"],
        )
        self.assertEqual(_codes(self.scenarios["fixable"]), ["profile_incomplete"])
        self.assertEqual(_codes(self.scenarios["pending"]), ["profile_incomplete"])
        self.assertEqual(_codes(self.scenarios["manual"]), [])
        self.assertEqual(
            sorted(_codes(self.scenarios["modal"])),
            ["profile_incomplete", "steam_id_missing"],
        )

    def test_refused_scenarios_create_no_signup(self) -> None:
        for name in ("multi", "fixable", "modal"):
            with self.subTest(name=name):
                scenario = self.scenarios[name]
                event = Event.objects.nocache().get(pk=scenario["event_pk"])
                user = CustomUser.objects.get(pk=scenario["user_pk"])
                with self.assertRaises(SignupRefused):
                    admit_signup(
                        event,
                        user,
                        intent=Commitment.MAIN,
                        actor=SignupActor(
                            user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB
                        ),
                    )
                self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_reset_clears_signups_and_restores_users(self) -> None:
        fixer = CustomUser.objects.get(pk=self.scenarios["fixable"]["user_pk"])
        fixer.nickname = "Fixed"
        fixer.save()
        event = Event.objects.nocache().get(pk=self.scenarios["fixable"]["event_pk"])
        with patch("events.signups.creation.transaction.on_commit"):
            admit_signup(
                event,
                fixer,
                intent=Commitment.MAIN,
                actor=SignupActor(
                    user=fixer, role=ActorRole.MEMBER, means=SignupMeans.WEB
                ),
            )
        populate_signup_refusals_data(force=True)
        fixer.refresh_from_db()
        self.assertIsNone(fixer.nickname)
        self.assertFalse(
            EventSignup.objects.filter(
                event__organization_id=SIGNUP_REFUSALS_ORG.pk
            ).exists()
        )

    def test_reset_leaves_other_organizations_alone(self) -> None:
        before = list(
            Organization.objects.exclude(pk=SIGNUP_REFUSALS_ORG.pk)
            .order_by("pk")
            .values_list("pk", "name")
        )
        populate_signup_refusals_data(force=True)
        after = list(
            Organization.objects.exclude(pk=SIGNUP_REFUSALS_ORG.pk)
            .order_by("pk")
            .values_list("pk", "name")
        )
        self.assertEqual(before, after)


class SignupRefusalsEndpointTest(TestCase):
    def test_endpoints_are_test_only_and_reset(self) -> None:
        factory = APIRequestFactory()
        with patch("tests.test_signup_refusals.isTestEnvironment", return_value=False):
            self.assertEqual(
                signup_refusals_data(
                    factory.get("/api/tests/signup-refusals/data/")
                ).status_code,
                404,
            )
            self.assertEqual(
                reset_signup_refusals(
                    factory.post("/api/tests/signup-refusals/reset/")
                ).status_code,
                404,
            )
        with patch("tests.test_signup_refusals.isTestEnvironment", return_value=True):
            reset = reset_signup_refusals(
                factory.post("/api/tests/signup-refusals/reset/")
            )
            self.assertEqual(reset.status_code, 200)
            data = signup_refusals_data(
                factory.get("/api/tests/signup-refusals/data/")
            ).data
        self.assertEqual(reset.data, data)
        self.assertEqual(
            set(data["scenarios"]),
            {"multi", "fixable", "pending", "manual", "modal", "members_only"},
        )

    def test_default_pending_and_manual_statuses(self) -> None:
        populate_signup_refusals_data(force=True)
        scenarios = signup_refusals_test_data()["scenarios"]
        statuses: dict[str, str] = {}
        for name in ("pending", "manual"):
            event = Event.objects.nocache().get(pk=scenarios[name]["event_pk"])
            user = CustomUser.objects.get(pk=scenarios[name]["user_pk"])
            with patch("events.signups.creation.transaction.on_commit"):
                signup = admit_signup(
                    event,
                    user,
                    intent=Commitment.MAIN,
                    actor=SignupActor(
                        user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB
                    ),
                )
            statuses[name] = signup.status
        self.assertEqual(statuses["pending"], SignupStatus.PENDING_APPROVAL)
        self.assertEqual(statuses["manual"], SignupStatus.RSVP)
