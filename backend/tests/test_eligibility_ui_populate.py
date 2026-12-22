from typing import Any
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from events.constants import Commitment
from events.models import Event, EventRepeater, EventSignup, OrgEventDefaults
from events.signups.admission import decide_signup
from org.models import Organization
from tests.data.eligibility_ui import (
    ELIGIBILITY_UI_EVENTS,
    ELIGIBILITY_UI_ORG,
    ELIGIBILITY_UI_USERS,
)
from tests.populate.eligibility_ui import (
    eligibility_ui_test_data,
    populate_eligibility_ui_data,
)
from tests.test_eligibility_ui import eligibility_ui_data, reset_eligibility_ui


def _reasons(scenario: dict[str, int]) -> list[tuple[str, dict[str, Any]]]:
    event = Event.objects.nocache().get(pk=scenario["event_pk"])
    user = CustomUser.objects.get(pk=scenario["user_pk"])
    result = decide_signup(event, user, intent=Commitment.MAIN, existing=None).result
    return [(str(r.code), dict(r.params)) for r in result.reasons]


class EligibilityUiPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_eligibility_ui_data(force=True)
        populate_eligibility_ui_data(force=True)
        self.scenarios: dict[str, dict[str, int]] = eligibility_ui_test_data()[
            "scenarios"
        ]

    def test_reruns_keep_one_copy_of_each_entity(self) -> None:
        populate_eligibility_ui_data()
        events = Event.objects.nocache().filter(organization_id=ELIGIBILITY_UI_ORG.pk)
        self.assertEqual(
            sorted(events.values_list("name", flat=True)),
            sorted(ELIGIBILITY_UI_EVENTS),
        )
        self.assertEqual(
            CustomUser.objects.filter(
                pk__in=[u.pk for u in ELIGIBILITY_UI_USERS]
            ).count(),
            len(ELIGIBILITY_UI_USERS),
        )
        self.assertFalse(EventSignup.objects.filter(event__in=events).exists())
        series = EventRepeater.objects.nocache().filter(
            organization_id=ELIGIBILITY_UI_ORG.pk
        )
        self.assertEqual(
            list(series.values_list("pk", flat=True)),
            [eligibility_ui_test_data()["series_pk"]],
        )
        self.assertFalse(Event.objects.filter(event_repeater__in=series).exists())

    def test_scenarios_produce_the_intended_reasons(self) -> None:
        self.assertEqual(
            _reasons(self.scenarios["refused"]),
            [("profile_incomplete", {"missing": ["nickname"]})],
        )
        self.assertEqual(
            sorted(code for code, _ in _reasons(self.scenarios["friend_id"])),
            ["profile_incomplete", "steam_id_missing"],
        )
        self.assertIn(
            ("profile_incomplete", {"missing": ["steam_id"]}),
            _reasons(self.scenarios["friend_id"]),
        )
        self.assertEqual(
            _reasons(self.scenarios["pending"]),
            [("profile_incomplete", {"missing": ["nickname"]})],
        )

    def test_reset_restores_the_org_defaults(self) -> None:
        OrgEventDefaults.objects.update_or_create(
            organization_id=ELIGIBILITY_UI_ORG.pk,
            defaults={"ineligible_signup_handling": "refuse"},
        )
        populate_eligibility_ui_data(force=True)
        self.assertFalse(
            OrgEventDefaults.objects.filter(
                organization_id=ELIGIBILITY_UI_ORG.pk
            ).exists()
        )

    def test_reset_leaves_other_organizations_alone(self) -> None:
        before = list(
            Organization.objects.exclude(pk=ELIGIBILITY_UI_ORG.pk)
            .order_by("pk")
            .values_list("pk", "name")
        )
        populate_eligibility_ui_data(force=True)
        after = list(
            Organization.objects.exclude(pk=ELIGIBILITY_UI_ORG.pk)
            .order_by("pk")
            .values_list("pk", "name")
        )
        self.assertEqual(before, after)


class EligibilityUiEndpointTest(TestCase):
    def test_endpoints_are_test_only_and_reset(self) -> None:
        factory = APIRequestFactory()
        target = "tests.test_eligibility_ui.isTestEnvironment"
        with patch(target, return_value=False):
            self.assertEqual(
                eligibility_ui_data(
                    factory.get("/api/tests/eligibility-ui/data/")
                ).status_code,
                404,
            )
            self.assertEqual(
                reset_eligibility_ui(
                    factory.post("/api/tests/eligibility-ui/reset/")
                ).status_code,
                404,
            )
        with patch(target, return_value=True):
            reset = reset_eligibility_ui(
                factory.post("/api/tests/eligibility-ui/reset/")
            )
            self.assertEqual(reset.status_code, 200)
            data = eligibility_ui_data(
                factory.get("/api/tests/eligibility-ui/data/")
            ).data
        self.assertEqual(reset.data, data)
        self.assertEqual(set(data["scenarios"]), {"refused", "friend_id", "pending"})
