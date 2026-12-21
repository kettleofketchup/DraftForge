from typing import Any

from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from events.constants import Commitment
from events.eligibility_contract.reasons import ReasonCode
from events.models import Event
from events.signups.admission import decide_signup
from org.models import MemberRsvpRestriction
from tests.data.rsvp_restrictions import RSVP_RESTRICTIONS_ORG
from tests.populate.rsvp_restrictions import (
    populate_rsvp_restrictions_data,
    rsvp_restrictions_test_data,
)


def _codes(data: dict[str, Any], user_pk: int, intent: str) -> list[str]:
    event = Event.objects.nocache().get(pk=data["event_pk"])
    user = CustomUser.objects.get(pk=user_pk)
    result = decide_signup(event, user, intent=intent, existing=None).result
    return [str(r.code) for r in result.reasons]


class RsvpRestrictionsPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_rsvp_restrictions_data(force=True)
        populate_rsvp_restrictions_data()
        self.data: dict[str, Any] = rsvp_restrictions_test_data()

    def test_reruns_keep_one_event_and_one_active_restriction(self) -> None:
        populate_rsvp_restrictions_data(force=True)
        self.assertEqual(
            Event.objects.nocache()
            .filter(organization_id=RSVP_RESTRICTIONS_ORG.pk)
            .count(),
            1,
        )
        rows = MemberRsvpRestriction.objects.nocache().filter(
            org_user__organization_id=RSVP_RESTRICTIONS_ORG.pk
        )
        self.assertEqual(rows.count(), 1)
        self.assertEqual(rows.active(timezone.now()).count(), 1)

    def test_restricted_member_is_limited_to_maybe(self) -> None:
        restricted = self.data["restricted_pk"]
        self.assertEqual(
            _codes(self.data, restricted, Commitment.MAIN),
            [str(ReasonCode.RSVP_RESTRICTED)],
        )
        self.assertEqual(_codes(self.data, restricted, Commitment.MAYBE), [])
        self.assertEqual(_codes(self.data, self.data["member_pk"], Commitment.MAIN), [])
