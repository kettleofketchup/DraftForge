from typing import Any
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from events.constants import Commitment, SignupStatus
from events.eligibility_contract.reasons import ReasonCode
from events.models import Event
from events.signups.admission import decide_signup
from events.signups.ledger import SignupActor
from events.signups.lifecycle import process_rsvp
from tests.data.signup_windows import SIGNUP_WINDOWS_EVENTS, SIGNUP_WINDOWS_ORG
from tests.populate.signup_windows import (
    populate_signup_windows_data,
    signup_windows_test_data,
)
from tests.test_signup_windows import reset_signup_windows


class SignupWindowsPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_signup_windows_data()
        populate_signup_windows_data()
        self.data: dict[str, Any] = signup_windows_test_data()

    def _codes(self, event_key: str, user_key: str) -> list[str]:
        event = Event.objects.nocache().get(pk=self.data[event_key])
        user = CustomUser.objects.get(pk=self.data[user_key])
        return decide_signup(
            event, user, intent=Commitment.MAIN, existing=None
        ).result.codes

    def test_reruns_keep_one_copy_of_each_event(self) -> None:
        names = Event.objects.nocache().filter(organization_id=SIGNUP_WINDOWS_ORG.pk)
        self.assertEqual(
            sorted(names.values_list("name", flat=True)), sorted(SIGNUP_WINDOWS_EVENTS)
        )

    def test_early_ranks_open_before_everyone(self) -> None:
        self.assertEqual(self._codes("early_event_pk", "host_pk"), [])
        self.assertEqual(self._codes("early_event_pk", "contributor_pk"), [])
        self.assertEqual(
            self._codes("early_event_pk", "member_pk"),
            [ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
        )

    def test_late_event_waitlists_a_new_signup(self) -> None:
        event = Event.objects.nocache().get(pk=self.data["late_event_pk"])
        user = CustomUser.objects.get(pk=self.data["late_pk"])
        signup = process_rsvp(event, user, actor=SignupActor.system())
        self.assertEqual(signup.status, SignupStatus.WAITLISTED)


class SignupWindowsEndpointTest(TestCase):
    def test_reset_is_test_only(self) -> None:
        factory = APIRequestFactory()
        request = factory.post("/api/tests/signup-windows/reset/")
        with patch("tests.test_signup_windows.isTestEnvironment", return_value=False):
            self.assertEqual(reset_signup_windows(request).status_code, 404)
        with patch("tests.test_signup_windows.isTestEnvironment", return_value=True):
            response = reset_signup_windows(
                factory.post("/api/tests/signup-windows/reset/")
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, signup_windows_test_data())
