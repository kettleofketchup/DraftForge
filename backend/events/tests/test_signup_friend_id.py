from collections.abc import Callable
from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.utils import timezone as tz
from rest_framework.response import Response
from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import EventState, SignupStatus
from events.eligibility import recheck_signup
from events.models import Event, EventSignup
from events.tests.base import EventTestCase
from org.models import Organization, OrgUser
from user.models import PositionsModel

ENSURE = "events.eligibility.steam.ensure_steam_account_exists"
STEAM_ID_MISSING = "steam_id_missing"


class StaffSetFriendIdTest(EventTestCase):
    def setUp(self) -> None:
        self.held_event = self.make_event(
            require_steam_id=True, tournament_league=self.league
        )
        self.player = self.make_user()
        self.signup = self._held_signup(self.player, self_made=True)

    def _held_signup(self, user: CustomUser, *, self_made: bool) -> EventSignup:
        signup = EventSignup.objects.create(
            event=self.held_event,
            user=user,
            status=SignupStatus.PENDING_APPROVAL,
            self_made=self_made,
        )
        recheck_signup(signup)
        self.assertIn(STEAM_ID_MISSING, signup.unmet_requirements)
        return signup

    def _post(
        self, actor: CustomUser, fid: object, signup: EventSignup | None = None
    ) -> Response:
        client = APIClient()
        client.force_authenticate(actor)
        target = signup or self.signup
        return client.post(
            f"/api/events/signups/{target.pk}/friend-id/",
            {"steam_account_id": fid},
            format="json",
        )

    def _player(self) -> CustomUser:
        return CustomUser.objects.nocache().get(pk=self.player.pk)

    def test_org_staff_sets_id_verifies_and_clears_reason(self) -> None:
        resp = self._post(self.admin, "424242")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertNotIn(STEAM_ID_MISSING, resp.data["unmet_requirements"])
        player = self._player()
        self.assertEqual(player.steam_account_id, 424242)
        self.assertTrue(player.steam_account_verified)
        self.assertEqual(player.steam_account_verified_org_id, self.org.pk)
        signup = EventSignup.objects.nocache().get(pk=self.signup.pk)
        self.assertNotIn(STEAM_ID_MISSING, signup.unmet_requirements)
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)

    def test_league_staff_allowed(self) -> None:
        resp = self._post(self.league_staff, "434343")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(self._player().steam_account_id, 434343)
        self.assertTrue(self._player().steam_account_verified)

    def test_league_staff_refused_on_event_without_league(self) -> None:
        self.held_event.tournament_league = None
        self.held_event.save()
        resp = self._post(self.league_staff, "434343")
        self.assertEqual(resp.status_code, 403)
        self.assertIsNone(self._player().steam_account_id)

    def test_unrelated_user_forbidden(self) -> None:
        resp = self._post(self.unrelated_user, "444444")
        self.assertEqual(resp.status_code, 403)
        self.assertIsNone(self._player().steam_account_id)

    def test_anonymous_forbidden(self) -> None:
        resp = APIClient().post(
            f"/api/events/signups/{self.signup.pk}/friend-id/",
            {"steam_account_id": "444444"},
            format="json",
        )
        self.assertIn(resp.status_code, (401, 403))

    def test_signed_up_user_cannot_use_staff_endpoint(self) -> None:
        resp = self._post(self.player, "454545")
        self.assertEqual(resp.status_code, 403)
        self.assertIsNone(self._player().steam_account_id)

    def test_staff_cannot_set_own_id_through_own_signup(self) -> None:
        staff_signup = self._held_signup(self.league_staff, self_made=True)
        resp = self._post(self.league_staff, "464646", staff_signup)
        self.assertEqual(resp.status_code, 403)

    def test_fill_only_refuses_a_different_id(self) -> None:
        CustomUser.objects.filter(pk=self.player.pk).update(steam_account_id=111)
        resp = self._post(self.admin, "474747")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "friend_id_already_set")
        self.assertEqual(self._player().steam_account_id, 111)

    def test_duplicate_id_conflict_names_holder(self) -> None:
        holder = self.make_user()
        CustomUser.objects.filter(pk=holder.pk).update(steam_account_id=484848)
        resp = self._post(self.admin, "484848")
        self.assertEqual(resp.status_code, 409, resp.data)
        self.assertEqual(resp.data["code"], "steam_account_id_taken")
        self.assertEqual(resp.data["conflict"]["pk"], holder.pk)
        self.assertIsNone(self._player().steam_account_id)

    def test_malformed_and_blank_ids(self) -> None:
        for fid in ("abc", "", "0"):
            with self.subTest(fid=fid):
                resp = self._post(self.admin, fid)
                self.assertEqual(resp.status_code, 400, resp.data)
                self.assertEqual(resp.data["code"], "invalid_friend_id")
        self.assertIsNone(self._player().steam_account_id)

    @override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True)
    def test_unvouched_id_runs_steam_lookup(self) -> None:
        added = self.make_user()
        signup = self._held_signup(added, self_made=False)
        with patch(ENSURE, return_value=False) as ensure:
            resp = self._post(self.admin, "494949", signup)
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "steam_account_not_found")
        self.assertEqual(ensure.call_args.kwargs["budget_user"].pk, self.admin.pk)

    def test_unvouched_id_is_stored_unverified(self) -> None:
        added = self.make_user()
        signup = self._held_signup(added, self_made=False)
        resp = self._post(self.admin, "505050", signup)
        self.assertEqual(resp.status_code, 200, resp.data)
        stored = CustomUser.objects.nocache().get(pk=added.pk)
        self.assertEqual(stored.steam_account_id, 505050)
        self.assertFalse(stored.steam_account_verified)


class MemberFillsFriendIdTest(EventTestCase):
    def test_edit_profile_clears_reason(self) -> None:
        event = self.make_event(require_steam_id=True)
        player = self.make_user()
        signup = EventSignup.objects.create(
            event=event,
            user=player,
            status=SignupStatus.PENDING_APPROVAL,
            self_made=True,
        )
        recheck_signup(signup)
        self.assertIn(STEAM_ID_MISSING, signup.unmet_requirements)
        client = APIClient()
        client.force_authenticate(player)
        resp = client.post(
            "/api/profile_update", {"steam_account_id": 515152}, format="json"
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        signup.refresh_from_db()
        self.assertNotIn(STEAM_ID_MISSING, signup.unmet_requirements)
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)

    """The user-side path MySignupActions uses for a held signup."""

    def test_my_dota_profile_update_clears_reason(self) -> None:
        event = self.make_event(require_steam_id=True)
        player = self.make_user()
        signup = EventSignup.objects.create(
            event=event,
            user=player,
            status=SignupStatus.PENDING_APPROVAL,
            self_made=True,
        )
        recheck_signup(signup)
        self.assertIn(STEAM_ID_MISSING, signup.unmet_requirements)
        self.assertTrue(
            OrgUser.objects.filter(user=player, organization=self.org).exists()
        )
        client = APIClient()
        client.force_authenticate(player)
        resp = client.patch(
            f"/api/organizations/{self.org.pk}/my-dota-profile/update/",
            {"steam_account_id": "515151"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        signup = EventSignup.objects.nocache().get(pk=signup.pk)
        self.assertNotIn(STEAM_ID_MISSING, signup.unmet_requirements)
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)
        stored = CustomUser.objects.nocache().get(pk=player.pk)
        self.assertEqual(stored.steam_account_id, 515151)
        self.assertFalse(stored.steam_account_verified)


@override_settings(
    STEAM_ACCOUNT_LOOKUP_ENABLED=True,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class StaffFriendIdLookupOutsideAtomicTest(TransactionTestCase):
    """A staff actor who cannot vouch pays a live lookup, outside any atomic."""

    def setUp(self) -> None:
        cache.clear()
        self.owner = CustomUser.objects.create(username="sfl-owner")
        self.org = Organization.objects.create(name="SFL Org", owner=self.owner)
        self.org.staff.add(self.owner)
        self.player = CustomUser.objects.create(
            username="sfl-player", positions=PositionsModel.objects.create()
        )
        OrgUser.objects.create(user=self.player, organization=self.org)
        event = Event.objects.create(
            organization=self.org,
            name="SFL Event",
            scheduled_at=tz.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            created_by=self.owner,
            require_steam_id=True,
            require_mmr_verified=False,
            require_profile_complete=False,
        )
        self.signup = EventSignup.objects.create(
            event=event,
            user=self.player,
            status=SignupStatus.PENDING_APPROVAL,
            self_made=False,
        )
        recheck_signup(self.signup)
        self.in_atomic: list[bool] = []

    def _post(self, fid: str) -> Response:
        client = APIClient()
        client.force_authenticate(self.owner)
        return client.post(
            f"/api/events/signups/{self.signup.pk}/friend-id/",
            {"steam_account_id": fid},
            format="json",
        )

    def _lookup(self, exists: bool) -> Callable[..., bool]:
        def ensure(*_args: object, **kwargs: object) -> bool:
            self.in_atomic.append(connection.in_atomic_block)
            self.assertEqual(kwargs["budget_user"].pk, self.owner.pk)
            return exists

        return ensure

    def test_not_found_account_rejected(self) -> None:
        with patch(ENSURE, side_effect=self._lookup(False)):
            resp = self._post("616161")
        self.assertEqual(resp.status_code, 400, resp.data)
        self.assertEqual(resp.data["code"], "steam_account_not_found")
        self.assertEqual(self.in_atomic, [False])
        self.assertIsNone(CustomUser.objects.get(pk=self.player.pk).steam_account_id)
        signup = EventSignup.objects.get(pk=self.signup.pk)
        self.assertIn(STEAM_ID_MISSING, signup.unmet_requirements)

    def test_found_account_stored_and_reason_cleared(self) -> None:
        with patch(ENSURE, side_effect=self._lookup(True)):
            resp = self._post("626262")
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(self.in_atomic, [False])
        self.assertNotIn(STEAM_ID_MISSING, resp.data["unmet_requirements"])
        self.assertEqual(
            CustomUser.objects.get(pk=self.player.pk).steam_account_id, 626262
        )
