"""Series staffing is an event-local snapshot, separate from the config cascade."""

from datetime import time, timedelta
from unittest.mock import patch

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from events.models import Event, EventRepeater, EventSignup
from events.permissions import (
    has_event_operator_access,
    has_event_staff_access,
    has_org_or_league_staff_access,
)
from events.repeater import (
    create_off_schedule_event,
    generate_events_for_repeater,
    sync_future_events,
)
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from events.tournament_sync import restart_event_tournament
from org.models import Organization, OrgLog, OrgUser
from org.permissions import has_org_staff_access
from org.profile_merge import merge_profiles
from tournament.permissions import can_edit_tournament


class SeriesStaffTests(EventTestCase):
    def setUp(self) -> None:
        self.client = APIClient()
        self.host = self.user
        self.helper = self.user_incomplete
        self.series = EventRepeater.objects.create(
            organization=self.org,
            name="Weekly cup",
            created_by=self.admin,
            frequency="daily",
            time_of_day=time(18),
            starts_at=timezone.now().date() + timedelta(days=1),
            generate_days_ahead=2,
            discord_notify_new_events=False,
            discord_create_event=False,
        )
        self.url = f"/api/events/repeaters/{self.series.pk}/"
        self.roles = {"host_id": self.host.pk, "helper_ids": [self.helper.pk]}
        self.when = (timezone.now() + timedelta(days=3)).replace(minute=15)
        self.client.force_authenticate(self.admin)

    def assign(self) -> Response:
        response = self.client.put(self.url + "staff/", self.roles, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        return response

    def one_off(self) -> Event:
        return create_off_schedule_event(
            self.series, scheduled_at=self.when, created_by=self.admin
        )

    def test_assignments_validate_dedupe_and_audit(self) -> None:
        for invalid in [
            {"host_id": self.host.pk, "helper_ids": [self.host.pk]},
            {"host_id": None, "helper_ids": [99999999]},
            {"host_id": 99999999, "helper_ids": []},
        ]:
            response = self.client.put(self.url + "staff/", invalid, format="json")
            self.assertEqual(response.status_code, 400, response.content)
        self.roles["helper_ids"] = [self.helper.pk, self.helper.pk]
        data = self.assign().json()
        self.assertEqual(data["host"]["pk"], self.host.pk)
        self.assertEqual([h["pk"] for h in data["helpers"]], [self.helper.pk])
        self.assertTrue(data["user_can_manage_event_staff"])
        entry = OrgLog.objects.get(organization=self.org, action="set_event_staff")
        self.assertEqual(entry.details["event_repeater_id"], self.series.pk)
        self.assertEqual(entry.details["helper_ids"], [self.helper.pk])
        self.assertEqual(entry.actor, self.admin)
        self.assertFalse(self.series.events.exists())

    def test_only_admins_assign_and_cannot_move_grants_to_another_org(self) -> None:
        self.org.staff.add(self.unrelated_user)
        for actor in (None, self.host, self.unrelated_user, self.league_staff):
            self.client.force_authenticate(actor)
            self.assertFalse(
                self.client.get(self.url).json()["user_can_manage_event_staff"]
            )
            response = self.client.put(self.url + "staff/", self.roles, format="json")
            self.assertEqual(response.status_code, 403)
        self.client.force_authenticate(self.unrelated_user)
        response = self.client.patch(
            self.url, {"host": self.host.pk, "helpers": [self.helper.pk]}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.series.refresh_from_db()
        self.assertIsNone(self.series.host_id)
        self.assertFalse(self.series.helpers.exists())
        other = Organization.objects.create(name="Other", owner=self.admin)
        response = self.client.patch(
            self.url, {"organization": other.pk}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("organization", response.data)

    def test_generated_and_one_off_grants_are_scoped_to_each_instance(self) -> None:
        self.assign()
        # The caller still holds the series object from before the PUT.
        scheduled = generate_events_for_repeater(self.series)
        self.assertEqual(len(scheduled), 2)
        self.assertEqual(generate_events_for_repeater(self.series), [])
        for event in [*scheduled, self.one_off()]:
            self.assertEqual(event.host_id, self.host.pk)
            self.assertEqual(list(event.helpers.all()), [self.helper])
            self.assertEqual(event.created_by, self.admin)
            self.assertCountEqual(event.series_admins.all(), [self.host, self.helper])
            for user in (self.host, self.helper):
                self.assertTrue(has_event_staff_access(user, event))
                self.assertTrue(can_edit_tournament(user, event.tournament))
                self.assertTrue(has_event_operator_access(user, event))
                self.assertFalse(has_org_or_league_staff_access(user, event))
                self.assertFalse(has_org_staff_access(user, self.org))
                self.assertFalse(has_event_staff_access(user, self.event))
                self.assertFalse(has_event_staff_access(user, self.series))
                self.assert_viewer(user, event, True)
            self.assert_viewer(self.unrelated_user, event, False)
            self.assertFalse(can_edit_tournament(self.unrelated_user, event.tournament))

    def assert_viewer(self, user: CustomUser, event: Event, can_manage: bool) -> None:
        self.client.force_authenticate(user)
        data = self.client.get(f"/api/events/{event.pk}/").json()
        self.assertEqual(data["user_can_manage"], can_manage)
        self.assertEqual(data["user_is_series_admin_only"], can_manage)
        self.assertEqual(data["user_is_event_operator"], can_manage)
        self.assertFalse(data["user_can_manage_event_staff"])

    def test_helper_opens_signups_but_cannot_delegate_or_manage_series(self) -> None:
        self.assign()
        event = self.one_off()
        url = f"/api/events/{event.pk}/"
        self.client.force_authenticate(self.helper)
        self.assertEqual(self.client.post(url + "open_signups/").status_code, 200)
        self.assertEqual(self.client.get(self.url + "subscribers/").status_code, 403)
        self.assertEqual(self.client.patch(self.url, {"name": "X"}).status_code, 403)
        for target in (self.url, url):
            response = self.client.put(target + "staff/", self.roles, format="json")
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)

    def test_changing_defaults_does_not_restaff_existing_events(self) -> None:
        self.assign()
        first, second = generate_events_for_repeater(self.series)
        url = f"/api/events/{first.pk}/staff/"
        response = self.client.put(
            url, {"host_id": self.unrelated_user.pk, "helper_ids": []}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.roles = {"host_id": None, "helper_ids": []}
        self.assign()
        self.series.refresh_from_db()
        sync_future_events(self.series)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.host_id, self.unrelated_user.pk)
        self.assertFalse(first.series_admins.exists())
        self.assertTrue(has_event_operator_access(self.unrelated_user, first))
        self.assertTrue(can_edit_tournament(self.unrelated_user, first.tournament))
        self.assertFalse(can_edit_tournament(self.helper, first.tournament))
        self.assertTrue(can_edit_tournament(self.helper, second.tournament))
        self.assertFalse(has_event_staff_access(self.unrelated_user, first))
        self.assertEqual(second.host_id, self.host.pk)
        self.assertTrue(has_event_staff_access(self.helper, second))
        future = self.one_off()
        self.assertIsNone(future.host_id)
        self.assertFalse(future.helpers.exists())
        self.assertFalse(future.series_admins.exists())
        self.assertFalse(can_edit_tournament(self.helper, future.tournament))

    def test_tournament_restart_keeps_only_the_current_event_staff(self) -> None:
        self.assign()
        event = self.one_off()
        old_id = event.tournament_id
        self.client.force_authenticate(self.helper)
        self.assertEqual(
            self.client.post(f"/api/events/{event.pk}/open_signups/").status_code, 200
        )
        restarted = restart_event_tournament(event, actor=self.helper)
        self.assertNotEqual(restarted.pk, old_id)
        self.assertTrue(can_edit_tournament(self.helper, restarted))
        self.assertTrue(can_edit_tournament(self.host, restarted))
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            f"/api/events/{event.pk}/staff/",
            {"host_id": self.host.pk, "helper_ids": []},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(can_edit_tournament(self.helper, restarted))
        self.assertTrue(can_edit_tournament(self.host, restarted))

    def test_approval_does_not_grant_org_mmr_or_steam_identity_writes(self) -> None:
        self.assign()
        event = self.one_off()
        signup = EventSignup.objects.create(event=event, user=self.unrelated_user)
        self.client.force_authenticate(self.host)
        url = f"/api/events/signups/{signup.pk}/"
        self.assertFalse(self.client.get(url).json()["can_verify_steam_account"])
        self.assertEqual(
            self.client.post(
                url + "friend-id/", {"steam_account_id": "123"}
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(url + "approve/", {"mmr": 4000}).status_code, 403
        )
        response = self.client.post(url + "approve/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["status"], "approved")

    def test_departures_block_new_assignments_and_disable_existing_access(self) -> None:
        self.assign()
        event = self.one_off()
        OrgUser.objects.filter(organization=self.org, user=self.helper).update(
            is_active=False,
            deactivated_at=timezone.now(),
            deactivation_reason="discord_departure",
        )
        self.assertFalse(has_event_staff_access(self.helper, event))
        self.assertFalse(can_edit_tournament(self.helper, event.tournament))
        self.assert_viewer(self.helper, event, False)
        for occurrence in generate_events_for_repeater(self.series):
            self.assertFalse(occurrence.helpers.exists())
            self.assertEqual(list(occurrence.series_admins.all()), [self.host])
        self.client.force_authenticate(self.admin)
        response = self.client.put(
            self.url + "staff/",
            {"host_id": self.helper.pk, "helper_ids": []},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "inactive_org_member")

    def test_staff_write_failure_rolls_back_the_occurrence(self) -> None:
        self.assign()
        with patch.object(
            Event.series_admins.related_manager_cls, "add", side_effect=RuntimeError
        ):
            with self.assertRaises(RuntimeError):
                self.one_off()
        self.assertFalse(self.series.events.exists())

    def test_profile_merge_keeps_grants_without_double_staffing(self) -> None:
        self.assign()
        event = self.one_off()
        merge_profiles(self.helper, self.host, actor=SYSTEM)
        self.series.refresh_from_db()
        event.refresh_from_db()
        for target in (self.series, event):
            self.assertEqual(target.host_id, self.helper.pk)
            self.assertFalse(target.helpers.exists())
        self.assertTrue(has_event_staff_access(self.helper, event))
