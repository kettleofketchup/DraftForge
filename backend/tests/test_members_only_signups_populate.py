from typing import Any
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from events.constants import Commitment
from events.models import Event
from events.signups.admission import decide_signup
from org.models import OrgUser
from tests.data.members_only_signups import (
    MEMBERS_ONLY_ORG,
    MEMBERS_ONLY_USERS,
)
from tests.data.signup_refusals import SIGNUP_REFUSALS_ORG, SIGNUP_REFUSALS_USERS
from tests.populate.members_only_signups import (
    members_only_signups_test_data,
    populate_members_only_signups_data,
)
from tests.populate.signup_refusals import populate_signup_refusals_data
from tests.test_members_only_signups import reset_members_only_signups


class MembersOnlySignupsPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_members_only_signups_data(force=True)
        populate_members_only_signups_data()
        self.data: dict[str, Any] = members_only_signups_test_data()

    def test_reruns_keep_one_event_and_a_non_member(self) -> None:
        self.assertEqual(
            Event.objects.nocache().filter(organization_id=MEMBERS_ONLY_ORG.pk).count(),
            1,
        )
        self.assertFalse(
            OrgUser.objects.filter(
                organization_id=MEMBERS_ONLY_ORG.pk, user_id=self.data["user_pk"]
            ).exists()
        )
        self.assertTrue(
            OrgUser.objects.filter(
                organization_id=MEMBERS_ONLY_ORG.pk, user_id=self.data["host_pk"]
            ).exists()
        )

    def test_event_admits_the_non_member_until_edited(self) -> None:
        event = Event.objects.nocache().get(pk=self.data["event_pk"])
        user = CustomUser.objects.get(pk=self.data["user_pk"])
        result = decide_signup(event, user, intent=Commitment.MAIN, existing=None)
        self.assertEqual(list(result.result.reasons), [])

    def test_shares_no_rows_with_signup_refusals(self) -> None:
        self.assertNotEqual(MEMBERS_ONLY_ORG.pk, SIGNUP_REFUSALS_ORG.pk)
        self.assertFalse(
            {u.pk for u in MEMBERS_ONLY_USERS} & {u.pk for u in SIGNUP_REFUSALS_USERS}
        )
        event_pk = self.data["event_pk"]
        populate_signup_refusals_data(force=True)
        self.assertTrue(Event.objects.nocache().filter(pk=event_pk).exists())

    def test_endpoint_is_test_only(self) -> None:
        factory = APIRequestFactory()
        url = "/api/tests/members-only-signups/reset/"
        with patch(
            "tests.test_members_only_signups.isTestEnvironment", return_value=False
        ):
            self.assertEqual(
                reset_members_only_signups(factory.post(url)).status_code, 404
            )
        with patch(
            "tests.test_members_only_signups.isTestEnvironment", return_value=True
        ):
            response = reset_members_only_signups(factory.post(url))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.data), set(self.data))
