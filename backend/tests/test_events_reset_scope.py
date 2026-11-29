from datetime import time
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone as tz
from rest_framework.test import APIRequestFactory

from events.models import Event, EventRepeater
from org.models import Organization
from tests.data.organizations import E2E_TEMP_EVENT_PREFIX, EVENTS_ORG
from tests.populate.events import populate_events_data
from tests.populate.organizations import populate_organizations_and_leagues
from tests.populate.users import populate_test_auth_users
from tests.test_auth import reset_events_data
from tournament.models import Tournament


class EventsResetScopeTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        populate_organizations_and_leagues(force=True)
        populate_test_auth_users(force=True)
        populate_events_data(force=True)

    def setUp(self) -> None:
        self.org = Organization.objects.get(name=EVENTS_ORG.name)
        self.seeded_pks = set(
            Event.objects.filter(organization=self.org).values_list("pk", flat=True)
        )
        self.seeded_repeater_pks = set(
            EventRepeater.objects.filter(organization=self.org).values_list(
                "pk", flat=True
            )
        )

    def _reset(self) -> None:
        request = APIRequestFactory().post("/x/")
        with patch("tests.test_auth.isTestEnvironment", return_value=True):
            resp = reset_events_data(request)
        self.assertEqual(resp.status_code, 200, resp.data)

    def _event(self, name: str, **kwargs: object) -> Event:
        return Event.objects.create(
            organization=self.org, name=name, scheduled_at=tz.now(), **kwargs
        )

    def test_seeded_events_and_repeaters_survive(self) -> None:
        self.assertTrue(self.seeded_pks)
        self._reset()
        self.assertEqual(
            set(
                Event.objects.filter(organization=self.org).values_list("pk", flat=True)
            ),
            self.seeded_pks,
        )
        self.assertEqual(
            set(
                EventRepeater.objects.filter(organization=self.org).values_list(
                    "pk", flat=True
                )
            ),
            self.seeded_repeater_pks,
        )

    def test_test_repeater_events_are_deleted_with_the_repeater(self) -> None:
        repeater = EventRepeater.objects.create(
            organization=self.org,
            name="Throwaway Series",
            frequency="weekly",
            time_of_day=time(19, 0),
            starts_at=tz.now().date(),
        )
        generated = self._event("Throwaway Series Night", event_repeater=repeater)
        self._reset()
        self.assertFalse(EventRepeater.objects.filter(pk=repeater.pk).exists())
        self.assertFalse(Event.objects.filter(pk=generated.pk).exists())

    def test_temp_prefixed_events_are_deleted_with_their_tournament(self) -> None:
        tournament = Tournament.objects.create(
            name=f"{E2E_TEMP_EVENT_PREFIX}Cup", date_played=tz.now()
        )
        temp = self._event(f"{E2E_TEMP_EVENT_PREFIX}One-Off", tournament=tournament)
        self._reset()
        self.assertFalse(Event.objects.filter(pk=temp.pk).exists())
        self.assertFalse(Tournament.objects.filter(pk=tournament.pk).exists())

    def test_unprefixed_one_offs_and_other_orgs_are_kept(self) -> None:
        kept = self._event("Organizer One-Off")
        other_org = Organization.objects.exclude(pk=self.org.pk).first()
        assert other_org is not None
        other = Event.objects.create(
            organization=other_org,
            name=f"{E2E_TEMP_EVENT_PREFIX}Elsewhere",
            scheduled_at=tz.now(),
        )
        self._reset()
        self.assertTrue(Event.objects.filter(pk=kept.pk).exists())
        self.assertTrue(Event.objects.filter(pk=other.pk).exists())
