from typing import Any
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIRequestFactory

from events.models import Event, EventRepeater, OrgEventDefaults
from org.models import Organization
from tests.data.roster_config import ROSTER_CONFIG_ORG, ROSTER_CONFIG_OWNER
from tests.populate.roster_config import (
    populate_roster_config_data,
    roster_config_test_data,
)
from tests.test_roster_config import reset_roster_config


class RosterConfigPopulateTest(TestCase):
    def setUp(self) -> None:
        populate_roster_config_data(force=True)
        populate_roster_config_data()
        self.data: dict[str, Any] = roster_config_test_data()

    def test_reruns_keep_one_series_and_one_event(self) -> None:
        org = ROSTER_CONFIG_ORG.pk
        self.assertEqual(Event.objects.nocache().filter(organization_id=org).count(), 1)
        self.assertEqual(
            EventRepeater.objects.nocache().filter(organization_id=org).count(), 1
        )
        event = Event.objects.nocache().get(pk=self.data["event_pk"])
        self.assertIsNone(event.roster_template)
        self.assertEqual(
            Organization.objects.get(pk=org).owner_id, ROSTER_CONFIG_OWNER.pk
        )

    def test_force_resets_the_org_defaults(self) -> None:
        OrgEventDefaults.objects.update_or_create(
            organization_id=ROSTER_CONFIG_ORG.pk,
            defaults={"roster_template": {"rosters": []}},
        )
        populate_roster_config_data(force=True)
        self.assertFalse(
            OrgEventDefaults.objects.nocache()
            .filter(organization_id=ROSTER_CONFIG_ORG.pk)
            .exists()
        )

    def test_reset_endpoint_is_test_only_and_returns_the_pks(self) -> None:
        factory = APIRequestFactory()
        url = "/api/tests/roster-config/reset/"
        with patch("tests.test_roster_config.isTestEnvironment", return_value=False):
            self.assertEqual(reset_roster_config(factory.post(url)).status_code, 404)
        with patch("tests.test_roster_config.isTestEnvironment", return_value=True):
            response = reset_roster_config(factory.post(url))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["org_pk"], ROSTER_CONFIG_ORG.pk)
        self.assertEqual(response.data["owner_pk"], ROSTER_CONFIG_OWNER.pk)
