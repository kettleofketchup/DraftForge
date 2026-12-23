from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from events.models import Event
from events.signups.placement import placement_violations
from org.models import OrgUser
from tests.data.members_only_signups import MEMBERS_ONLY_ORG, MEMBERS_ONLY_USERS
from tests.data.staff_placement import STAFF_PLACEMENT_ORG, STAFF_PLACEMENT_USERS
from tests.populate.staff_placement import (
    populate_staff_placement_data,
    staff_placement_test_data,
)
from tests.test_staff_placement import reset_staff_placement


class StaffPlacementPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_staff_placement_data(force=True)
        populate_staff_placement_data()
        self.data: dict[str, Any] = staff_placement_test_data()

    def _codes(self, user_pk: int) -> list[str]:
        event = Event.objects.nocache().get(pk=self.data["event_pk"])
        user = CustomUser.objects.get(pk=user_pk)
        return [
            v.code
            for v in placement_violations(event, user, actor=None, now=timezone.now())
        ]

    def test_reruns_keep_one_event_and_memberships(self) -> None:
        org_users = OrgUser.objects.filter(organization_id=STAFF_PLACEMENT_ORG.pk)
        self.assertEqual(
            Event.objects.nocache()
            .filter(organization_id=STAFF_PLACEMENT_ORG.pk)
            .count(),
            1,
        )
        self.assertEqual(
            set(org_users.values_list("user_id", flat=True)),
            {self.data["host_pk"], self.data["member_pk"]},
        )

    def test_member_is_eligible_and_outsider_breaks_two_rules(self) -> None:
        self.assertEqual(self._codes(self.data["member_pk"]), [])
        self.assertEqual(
            self._codes(self.data["outsider_pk"]),
            ["not_a_member", "steam_id_missing"],
        )

    def test_shares_no_rows_with_members_only(self) -> None:
        self.assertNotEqual(STAFF_PLACEMENT_ORG.pk, MEMBERS_ONLY_ORG.pk)
        self.assertFalse(
            {u.pk for u in STAFF_PLACEMENT_USERS} & {u.pk for u in MEMBERS_ONLY_USERS}
        )

    def test_endpoint_is_test_only(self) -> None:
        factory = APIRequestFactory()
        url = "/api/tests/staff-placement/reset/"
        with patch("tests.test_staff_placement.isTestEnvironment", return_value=False):
            self.assertEqual(reset_staff_placement(factory.post(url)).status_code, 404)
        with patch("tests.test_staff_placement.isTestEnvironment", return_value=True):
            response = reset_staff_placement(factory.post(url))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), set(self.data))
