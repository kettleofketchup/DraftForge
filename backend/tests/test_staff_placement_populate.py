from typing import Any
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from events.constants import Commitment, RosterPlacement, SignupStatus
from events.models import Event, EventSignup
from events.rosters.placement import decide_placement, event_rosters, open_general_seats
from events.rosters.schemas import RosterTemplate
from events.signups.placement import placement_violations
from org.models import Organization, OrgUser
from org.settings_constants import StaffOverridePolicy, default_warning_codes
from org.settings_service import get_org_settings, update_org_settings
from tests.data.members_only_signups import MEMBERS_ONLY_ORG, MEMBERS_ONLY_USERS
from tests.data.on_behalf_signups import ON_BEHALF_USERS
from tests.data.staff_placement import (
    STAFF_PLACEMENT_GATED_USERS,
    STAFF_PLACEMENT_ORG,
    STAFF_PLACEMENT_USERS,
)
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

    def _post(self, body: dict[str, Any] | None = None) -> Any:
        factory = APIRequestFactory()
        request = factory.post(
            "/api/tests/staff-placement/reset/", body or {}, format="json"
        )
        with patch("tests.test_staff_placement.isTestEnvironment", return_value=True):
            return reset_staff_placement(request)

    def _gated_row(self, user_pk: int) -> EventSignup:
        return EventSignup.objects.nocache().get(
            event_id=self.data["gated_event_pk"], user_id=user_pk
        )

    def test_reruns_keep_both_events_and_memberships(self) -> None:
        org_users = OrgUser.objects.filter(organization_id=STAFF_PLACEMENT_ORG.pk)
        self.assertEqual(
            Event.objects.nocache()
            .filter(organization_id=STAFF_PLACEMENT_ORG.pk)
            .count(),
            2,
        )
        self.assertEqual(
            set(org_users.values_list("user_id", flat=True)),
            {
                self.data["host_pk"],
                self.data["member_pk"],
                *(u.pk for u in STAFF_PLACEMENT_GATED_USERS),
            },
        )

    def test_reset_sets_policy_and_invalidates_cache(self) -> None:
        org = Organization.objects.get(pk=STAFF_PLACEMENT_ORG.pk)
        self.assertEqual(get_org_settings(org).staff_override_policy, "silent")
        response = self._post({"policy": "block"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(get_org_settings(org).staff_override_policy, "block")

    def test_reset_without_policy_keeps_default(self) -> None:
        org = Organization.objects.get(pk=STAFF_PLACEMENT_ORG.pk)
        update_org_settings(
            org,
            actor=None,
            changes={
                "staff_override_policy": StaffOverridePolicy.CONFIRM,
                "staff_override_warning_codes": ["over_capacity"],
            },
        )
        self.assertEqual(self._post().status_code, 200)
        row = get_org_settings(org)
        self.assertEqual(row.staff_override_policy, StaffOverridePolicy.SILENT)
        self.assertEqual(row.staff_override_warning_codes, default_warning_codes())

    def test_reset_unknown_policy_400(self) -> None:
        response = self._post({"policy": "sometimes"})
        self.assertEqual(response.status_code, 400)
        org = Organization.objects.get(pk=STAFF_PLACEMENT_ORG.pk)
        self.assertEqual(get_org_settings(org).staff_override_policy, "silent")

    def test_gated_template_is_stored_normalized(self) -> None:
        event = Event.objects.nocache().get(pk=self.data["gated_event_pk"])
        self.assertEqual(
            event.roster_template,
            RosterTemplate.model_validate(event.roster_template).model_dump(
                mode="json"
            ),
        )

    def test_gated_event_has_awaiting_sort_and_out_of_range_rows(self) -> None:
        event = Event.objects.nocache().get(pk=self.data["gated_event_pk"])
        rosters = {r.key: r for r in event_rosters(event)}
        self.assertEqual(list(rosters), ["upper", "lower"])
        for index, key in enumerate(rosters):
            self.assertEqual(
                open_general_seats(event, rosters[key], first=index == 0), 0
            )
        seated = {
            key: set(
                EventSignup.objects.nocache()
                .filter(
                    event=event,
                    roster=roster,
                    placement=RosterPlacement.MAIN,
                    status=SignupStatus.APPROVED,
                )
                .values_list("user_id", flat=True)
            )
            for key, roster in rosters.items()
        }
        self.assertEqual(seated["upper"], set(self.data["upper_seated_pks"]))
        self.assertEqual(seated["lower"], set(self.data["lower_seated_pks"]))

        sort_pk = self.data["awaiting_sort_pk"]
        out_pk = self.data["out_of_range_pk"]
        self.assertEqual(
            decide_placement(event, sort_pk).placement, RosterPlacement.AWAITING_SORT
        )
        self.assertEqual(
            decide_placement(event, out_pk).placement, RosterPlacement.OUT_OF_RANGE
        )
        self.assertEqual(
            self._gated_row(sort_pk).placement, RosterPlacement.AWAITING_SORT
        )
        self.assertEqual(
            self._gated_row(out_pk).placement, RosterPlacement.OUT_OF_RANGE
        )
        for pk in (sort_pk, out_pk):
            self.assertEqual(self._gated_row(pk).status, SignupStatus.WAITLISTED)
            self.assertIsNone(self._gated_row(pk).roster_id)

        maybe = self._gated_row(self.data["fill_maybe_pk"])
        self.assertEqual(maybe.commitment, Commitment.MAYBE)
        self.assertEqual(maybe.placement, RosterPlacement.FILL)
        self.assertEqual(maybe.roster_id, rosters["upper"].pk)
        self.assertEqual(maybe.status, SignupStatus.WAITLISTED)

    def test_member_is_eligible_and_outsider_breaks_two_rules(self) -> None:
        self.assertEqual(self._codes(self.data["member_pk"]), [])
        self.assertEqual(
            self._codes(self.data["outsider_pk"]),
            ["not_a_member", "steam_id_missing"],
        )

    def test_shares_no_rows_with_members_only(self) -> None:
        self.assertNotEqual(STAFF_PLACEMENT_ORG.pk, MEMBERS_ONLY_ORG.pk)
        ours = {u.pk for u in (*STAFF_PLACEMENT_USERS, *STAFF_PLACEMENT_GATED_USERS)}
        self.assertFalse(ours & {u.pk for u in MEMBERS_ONLY_USERS})
        self.assertFalse(ours & {u.pk for u in ON_BEHALF_USERS})
        self.assertEqual(
            sorted(u.pk for u in STAFF_PLACEMENT_GATED_USERS), list(range(9673, 9680))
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
