from typing import Any

from django.test import TestCase

from events.models import Event, EventSignup
from tests.data.proof_requirements import PROOF_ORG
from tests.populate.proof_requirements import (
    populate_proof_requirements_data,
    proof_requirements_test_data,
)


class ProofRequirementsPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_proof_requirements_data(force=True)
        populate_proof_requirements_data()
        self.data: dict[str, Any] = proof_requirements_test_data()

    def test_reruns_keep_two_events_and_one_held_signup(self) -> None:
        populate_proof_requirements_data(force=True)
        self.assertEqual(
            Event.objects.nocache().filter(organization_id=PROOF_ORG.pk).count(), 2
        )
        self.assertEqual(
            EventSignup.objects.nocache()
            .filter(event__organization_id=PROOF_ORG.pk)
            .count(),
            1,
        )

    def test_held_signup_names_the_missing_proof(self) -> None:
        signup = EventSignup.objects.nocache().get(pk=self.data["held_signup_pk"])
        self.assertEqual(signup.status, "pending_approval")
        self.assertEqual(signup.unmet_requirements, ["proof_missing"])

    def test_steam_event_requires_a_steam_id(self) -> None:
        event = Event.objects.nocache().get(pk=self.data["steam_event_pk"])
        self.assertTrue(event.steam_id_required)
