from datetime import timedelta
from typing import Any
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser, GameType
from events.constants import EventState, SignupStatus
from events.discord.state import signup_list_queryset
from events.models import Event, EventSignup
from events.signups.serializers import EventSignupSerializer
from events.tests.base import EventTestCase
from events.tests.test_signup_endpoint import ENSURE, LOCMEM, NOTICE, fake_ensure
from org.models import Organization, OrgUser
from steam.services import account_lookup
from steam.services.account_lookup import USER_LOOKUP_LIMIT, user_budget_key


class FriendIdStatusTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.event_fid = self.make_event(require_steam_id=True)
        self.api = APIClient()

    def signup(self, event: Event | None = None, **user_fields: object) -> EventSignup:
        user = self.make_user()
        user.steam_account_id = 840000 + user.pk
        for name, value in user_fields.items():
            setattr(user, name, value)
        user.save()
        return EventSignup.objects.create(
            event=event or self.event_fid, user=user, status=SignupStatus.RSVP
        )

    def status_for(self, signup: EventSignup, viewer: CustomUser) -> Any:
        self.api.force_authenticate(viewer)
        resp = self.api.get(f"/api/events/signups/?event={signup.event_id}")
        self.assertEqual(resp.status_code, 200, resp.content)
        rows = {row["id"]: row for row in resp.json()}
        return rows[signup.pk]["friend_id_status"]

    def test_values_for_staff(self) -> None:
        now = timezone.now()
        cases: list[tuple[str, dict[str, object], str | None]] = [
            ("legacy", {}, None),
            ("lookup_failed", {"steam_account_lookup_failed_at": now}, "unconfirmed"),
            ("not_found", {"steam_account_not_found_at": now}, "not_found"),
            (
                "verified_and_not_found",
                {
                    "steam_account_not_found_at": now,
                    "steam_account_verified_at": now,
                },
                None,
            ),
            (
                "checked",
                {"steam_account_exists_checked_at": now},
                None,
            ),
        ]
        for label, fields, expected in cases:
            with self.subTest(label):
                signup = self.signup(**fields)
                self.assertEqual(self.status_for(signup, self.admin), expected)

    def test_event_without_requirement_is_none(self) -> None:
        plain = self.make_event()
        signup = self.signup(event=plain, steam_account_not_found_at=timezone.now())
        self.assertIsNone(self.status_for(signup, self.admin))

    def test_profile_complete_requirement_counts(self) -> None:
        event = self.make_event(require_profile_complete=True)
        signup = self.signup(event=event, steam_account_lookup_failed_at=timezone.now())
        self.assertEqual(self.status_for(signup, self.admin), "unconfirmed")

    def test_visibility(self) -> None:
        signup = self.signup(steam_account_not_found_at=timezone.now())
        self.assertEqual(self.status_for(signup, signup.user), "not_found")
        self.assertEqual(self.status_for(signup, self.admin), "not_found")
        self.assertIsNone(self.status_for(signup, self.unrelated_user))
        self.api.force_authenticate(None)
        resp = self.api.get(f"/api/events/signups/?event={signup.event_id}")
        self.assertIsNone(resp.json()[0]["friend_id_status"])

    def test_list_queryset_selects_user_and_event(self) -> None:
        selected = signup_list_queryset(self.event_fid.pk, for_list=True).query
        self.assertIn("user", selected.select_related)
        self.assertIn("event", selected.select_related)

    def test_list_query_count_unchanged(self) -> None:
        now = timezone.now()
        for fields in (
            {},
            {"steam_account_lookup_failed_at": now},
            {"steam_account_not_found_at": now},
        ):
            self.signup(**fields)
        self.api.force_authenticate(self.admin)
        url = f"/api/events/signups/?event={self.event_fid.pk}"
        self.api.get(url)

        with CaptureQueriesContext(connection) as without:
            with patch.object(
                EventSignupSerializer, "get_friend_id_status", return_value=None
            ):
                baseline = self.api.get(url)
        with CaptureQueriesContext(connection) as with_field:
            resp = self.api.get(url)
        self.assertEqual(baseline.status_code, 200)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(
            sorted(row["friend_id_status"] or "" for row in resp.json()),
            ["", "not_found", "unconfirmed"],
        )
        self.assertEqual(len(with_field), len(without))


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class UnconfirmedSignupAgreementTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.event_fid = self.make_event(require_steam_id=True)
        self.api = APIClient()

    def test_stored_unreachable_notice_matches_staff_marker(self) -> None:
        user = self.make_user()
        user.steam_account_id = 850001
        user.save()
        self.api.force_authenticate(user)
        with patch(ENSURE, side_effect=fake_ensure(None)):
            resp = self.api.post(
                f"/api/events/{self.event_fid.pk}/signup/",
                {"intent": "rsvp", "profile": {}},
                format="json",
            )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["friend_id_notice"], NOTICE.format(id=850001))
        self.assertEqual(resp.json()["friend_id_status"], "unconfirmed")

        self.api.force_authenticate(self.admin)
        rows = self.api.get(f"/api/events/signups/?event={self.event_fid.pk}").json()
        row = next(r for r in rows if r["user"] == user.pk)
        self.assertEqual(row["friend_id_status"], "unconfirmed")


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class UnconfirmedSignupBudgetAgreementTest(TransactionTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.owner = CustomUser.objects.create(username="fis-owner")
        self.org = Organization.objects.create(name="FIS Org", owner=self.owner)
        self.event = Event.objects.create(
            organization=self.org,
            name="FIS Event",
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            created_by=self.owner,
            auto_approve=True,
            game_type=GameType.DEADLOCK,
            require_steam_id=True,
        )
        self.user = CustomUser.objects.create(
            username="fis-user", steam_account_id=868686
        )
        OrgUser.objects.create(user=self.user, organization=self.org)
        log_patcher = patch.object(account_lookup, "log")
        log_patcher.start()
        self.addCleanup(log_patcher.stop)
        fetch_patcher = patch.object(
            account_lookup, "_fetch", side_effect=requests.Timeout("down")
        )
        self.fetch = fetch_patcher.start()
        self.addCleanup(fetch_patcher.stop)

    def test_exhausted_budget_and_unreachable_marks_unconfirmed(self) -> None:
        budget = user_budget_key(self.user.pk)
        cache.set(budget, USER_LOOKUP_LIMIT + 1, 3600)
        api = APIClient()
        api.force_authenticate(self.user)
        resp = api.post(
            f"/api/events/{self.event.pk}/signup/",
            {"intent": "rsvp", "profile": {}},
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.fetch.assert_called_once()
        self.assertEqual(resp.json()["friend_id_notice"], NOTICE.format(id=868686))
        self.assertEqual(cache.get(budget), USER_LOOKUP_LIMIT + 1)

        api.force_authenticate(self.owner)
        rows = api.get(f"/api/events/signups/?event={self.event.pk}").json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["friend_id_status"], "unconfirmed")
