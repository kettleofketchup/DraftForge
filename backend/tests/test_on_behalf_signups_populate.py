from typing import Any
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from events.constants import Commitment
from events.eligibility_contract.reasons import ReasonCode
from events.models import Event
from events.signups.admission import decide_on_behalf
from org.models import OrgUser
from tests.data.members_only_signups import MEMBERS_ONLY_ORG, MEMBERS_ONLY_USERS
from tests.data.on_behalf_signups import ON_BEHALF_ORG, ON_BEHALF_USERS
from tests.populate.on_behalf_signups import (
    on_behalf_signups_test_data,
    populate_on_behalf_signups_data,
)
from tests.test_on_behalf_signups import reset_on_behalf_signups


class OnBehalfSignupsPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_on_behalf_signups_data(force=True)
        populate_on_behalf_signups_data()
        self.data: dict[str, Any] = on_behalf_signups_test_data()
        self.event = Event.objects.nocache().get(pk=self.data["event_pk"])
        self.actor = CustomUser.objects.get(pk=self.data["actor_pk"])

    def _codes(self, target_pk: int) -> set[str]:
        target = CustomUser.objects.get(pk=target_pk)
        decision = decide_on_behalf(
            self.event, self.actor, target, intent=Commitment.MAIN, existing=None
        )
        return {r.code for r in decision.result.reasons}

    def test_reruns_keep_one_event_and_every_member(self) -> None:
        self.assertEqual(
            Event.objects.nocache().filter(organization_id=ON_BEHALF_ORG.pk).count(),
            1,
        )
        self.assertEqual(
            set(
                OrgUser.objects.filter(organization_id=ON_BEHALF_ORG.pk).values_list(
                    "user_id", flat=True
                )
            ),
            {u.pk for u in ON_BEHALF_USERS},
        )
        self.assertTrue(self.event.allow_on_behalf_signups)

    def test_ready_member_can_be_signed_up(self) -> None:
        self.assertEqual(self._codes(self.data["ready_pk"]), set())

    def test_incomplete_member_is_refused_with_their_reasons(self) -> None:
        self.assertEqual(
            self._codes(self.data["incomplete_pk"]),
            {ReasonCode.PROFILE_INCOMPLETE, ReasonCode.STEAM_ID_MISSING},
        )

    def test_shares_no_rows_with_members_only(self) -> None:
        self.assertNotEqual(ON_BEHALF_ORG.pk, MEMBERS_ONLY_ORG.pk)
        self.assertFalse(
            {u.pk for u in ON_BEHALF_USERS} & {u.pk for u in MEMBERS_ONLY_USERS}
        )

    def test_endpoint_is_test_only(self) -> None:
        factory = APIRequestFactory()
        url = "/api/tests/on-behalf-signups/reset/"
        with patch(
            "tests.test_on_behalf_signups.isTestEnvironment", return_value=False
        ):
            self.assertEqual(
                reset_on_behalf_signups(factory.post(url)).status_code, 404
            )
        with patch("tests.test_on_behalf_signups.isTestEnvironment", return_value=True):
            response = reset_on_behalf_signups(factory.post(url))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), set(self.data))
