from collections.abc import Callable
from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser, GameType
from events.constants import Commitment, SignupStatus
from events.eligibility import (
    EligibilityResult,
    Reason,
    ReasonCode,
    Rule,
    Severity,
    evaluate_signup,
    friend_id_check_needed,
)
from events.models import Event, EventSignup, EventState
from events.ready_check_constants import DROPPED_SIGNUP_MESSAGE
from events.signups import admission
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from org.models import Organization, OrgUser
from steam.services.account_lookup import (
    SteamLookupRateLimited,
    cached_exists_key,
    unreachable_key,
)


class SignupEndpointAuthTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.org = Organization.objects.create(name="Org")
        self.event = Event.objects.create(
            name="Evt",
            organization=self.org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            allow_active_mmr=True,
            allow_previous_rank=True,
            allow_battlecup_rating=True,
        )

    def test_unauthenticated_returns_403(self):
        # DRF returns 403 (not 401) when only SessionAuthentication is
        # configured because SessionAuthentication.authenticate_header()
        # returns None — without a WWW-Authenticate header DRF emits 403.
        # Matches the project-wide convention (see events.tests.test_api).
        resp = self.client.post(
            f"/api/events/{self.event.pk}/signup/",
            {"intent": "rsvp"},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)

    def test_wrong_state_returns_400(self):
        self.event.state = EventState.CANCELLED
        self.event.save()
        user = CustomUser.objects.create(username="alice")
        self.client.force_authenticate(user)
        resp = self.client.post(
            f"/api/events/{self.event.pk}/signup/",
            {"intent": "rsvp"},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("not accepting signups", resp.json()["error"])

    def test_invalid_intent_returns_400(self):
        user = CustomUser.objects.create(username="alice")
        self.client.force_authenticate(user)
        resp = self.client.post(
            f"/api/events/{self.event.pk}/signup/",
            {"intent": "bogus"},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)

    def test_unknown_profile_field_rejected(self):
        user = CustomUser.objects.create(username="alice")
        self.client.force_authenticate(user)
        resp = self.client.post(
            f"/api/events/{self.event.pk}/signup/",
            {"intent": "rsvp", "profile": {"unknown_field": "x"}},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)


class SignupEndpointHappyPathTests(TestCase):
    def setUp(self):
        from datetime import timedelta

        from django.utils import timezone

        self.client = APIClient()
        self.org = Organization.objects.create(name="Org")
        self.event = Event.objects.create(
            name="Evt",
            organization=self.org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            allow_active_mmr=True,
            allow_previous_rank=True,
            allow_battlecup_rating=True,
            min_players=2,
            max_players=10,
        )
        self.user = CustomUser.objects.create(username="alice")
        self.client.force_authenticate(self.user)

    def test_empty_patch_creates_signup(self):
        resp = self.client.post(
            f"/api/events/{self.event.pk}/signup/",
            {"intent": "rsvp", "profile": {}},
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertIn("status", resp.json())

    def test_full_patch_creates_signup_and_writes_profile(self):
        resp = self.client.post(
            f"/api/events/{self.event.pk}/signup/",
            {
                "intent": "rsvp",
                "profile": {
                    "steam_account_id": "12345",
                    "positions": [1, 2],
                    "rank_status": "active",
                    "rank_medal": "Legend 4",
                },
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        from org.models import OrgUser
        from org.models_profiles import PlayerDotaProfile

        org_user = OrgUser.objects.get(user=self.user, organization=self.org)
        profile = PlayerDotaProfile.objects.get(org_user=org_user)
        self.assertEqual(profile.rank_medal, "Legend 4")
        self.user.refresh_from_db()
        self.assertEqual(self.user.steam_account_id, 12345)

    def test_tentative_intent_creates_tentative_signup(self):
        resp = self.client.post(
            f"/api/events/{self.event.pk}/signup/",
            {"intent": "tentative"},
            format="json",
        )
        self.assertEqual(resp.status_code, 201)
        from events.models import EventSignup, SignupStatus

        signup = EventSignup.objects.get(event=self.event, user=self.user)
        self.assertEqual(signup.status, SignupStatus.TENTATIVE)


class SignupEndpointRollbackTests(TransactionTestCase):
    """Pin transactional rollback: when process_rsvp raises, profile writes from
    apply_signup_input must roll back too.

    Gate choice: the duplicate-signup gate inside _create_signup (raises
    ValueError "User has already signed up for this event.") is the only
    unambiguous hard gate that raises *inside* process_rsvp. The min_mmr and
    screenshot-required checks live in check_requirements() and only downgrade
    the signup status to PENDING_APPROVAL — they never raise — so they cannot
    drive a 400/rollback path from process_rsvp itself.
    """

    def test_process_rsvp_failure_rolls_back_profile_write(self):
        from datetime import timedelta

        from django.utils import timezone

        from app.models import CustomUser, GameType
        from events.models import (
            Event,
            EventSignup,
            EventState,
            SignupStatus,
            SignupType,
        )
        from org.models_profiles import PlayerDotaProfile

        org = Organization.objects.create(name="Org")
        event = Event.objects.create(
            name="Evt",
            organization=org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            allow_active_mmr=True,
            allow_previous_rank=True,
            allow_battlecup_rating=True,
        )
        user = CustomUser.objects.create(username="alice")

        # Pre-create an active signup to trigger the duplicate-signup raise inside
        # _create_signup (status RSVP is not in the auto-delete set
        # CANCELLED/REJECTED/TENTATIVE).
        EventSignup.objects.create(
            event=event,
            user=user,
            signup_type=SignupType.USER,
            status=SignupStatus.RSVP,
        )

        # Confirm no profile exists yet — the endpoint's apply_signup_input would
        # create it via get_or_create before process_rsvp runs.
        self.assertFalse(
            PlayerDotaProfile.objects.filter(org_user__user=user).exists(),
        )

        client = APIClient()
        client.force_authenticate(user)
        resp = client.post(
            f"/api/events/{event.pk}/signup/",
            {
                "intent": "rsvp",
                "profile": {
                    "steam_account_id": "12345",
                    "rank_status": "active",
                    "rank_medal": "Legend 4",
                },
            },
            format="json",
        )

        # process_rsvp raises ValueError -> view returns 400.
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("already signed up", resp.json()["error"])

        # Profile write inside apply_signup_input must have rolled back.
        org_user = OrgUser.objects.filter(user=user, organization=org).first()
        if org_user:
            self.assertFalse(
                PlayerDotaProfile.objects.filter(org_user=org_user).exists(),
                "PlayerDotaProfile should not exist after rollback; "
                f"got {PlayerDotaProfile.objects.filter(org_user=org_user).first()}",
            )
        user.refresh_from_db()
        self.assertIsNone(user.steam_account_id)

    def test_notify_signup_changed_fires_once_after_commit(self):
        from datetime import timedelta
        from unittest.mock import patch as mock_patch

        from django.utils import timezone

        from app.models import CustomUser, GameType
        from events.models import Event, EventState

        org = Organization.objects.create(name="Org")
        event = Event.objects.create(
            name="Evt",
            organization=org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            allow_active_mmr=True,
            allow_previous_rank=True,
            allow_battlecup_rating=True,
        )
        user = CustomUser.objects.create(username="alice")
        client = APIClient()
        client.force_authenticate(user)

        # The on_commit callback looks up the notifier on events.discord.
        with mock_patch("events.discord.notify_signup_changed") as spy:
            resp = client.post(
                f"/api/events/{event.pk}/signup/",
                {"intent": "rsvp"},
                format="json",
            )
            self.assertEqual(resp.status_code, 201, resp.content)

        # TransactionTestCase commits writes, so on_commit callbacks fire.
        # The endpoint relies on process_rsvp/_create_signup to register
        # notify_signup_changed exactly once via on_commit. The endpoint must NOT
        # double-register it.
        self.assertEqual(spy.call_count, 1)

    def test_discord_then_web_idempotent(self):
        from datetime import timedelta

        from django.utils import timezone

        from app.models import CustomUser, GameType
        from events.models import Event, EventSignup, EventState
        from events.signups.lifecycle import process_rsvp

        org = Organization.objects.create(name="Org")
        event = Event.objects.create(
            name="Evt",
            organization=org,
            game_type=GameType.DOTA2,
            scheduled_at=timezone.now() + timedelta(days=7),
            state=EventState.SIGNUPS_OPEN,
            allow_active_mmr=True,
            allow_previous_rank=True,
            allow_battlecup_rating=True,
        )
        user = CustomUser.objects.create(username="alice")
        # Simulate Discord-side signup first.
        process_rsvp(event, user, actor=SYSTEM)
        # Now web tries to sign up.
        client = APIClient()
        client.force_authenticate(user)
        resp = client.post(
            f"/api/events/{event.pk}/signup/",
            {"intent": "rsvp"},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        # Only one signup exists.
        self.assertEqual(EventSignup.objects.filter(event=event, user=user).count(), 1)


class SignupEndpointSteamGateTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()

    def _post(self, event: Event, profile: dict[str, object]) -> object:
        return self.api.post(
            f"/api/events/{event.pk}/signup/",
            {"intent": "rsvp", "profile": profile},
            format="json",
        )

    def test_friend_id_in_request_satisfies_require_steam_id(self) -> None:
        ev = self.make_event(require_steam_id=True)
        self.api.force_authenticate(self.make_user())
        resp = self._post(ev, {"steam_account_id": "98765"})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertIn(resp.json()["status"], ("approved", "confirmed"))

    def test_steamid_user_empty_patch_approved(self) -> None:
        ev = self.make_event(require_steam_id=True)
        self.api.force_authenticate(self.make_user(steamid=76561197960365432))
        resp = self._post(ev, {})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertIn(resp.json()["status"], ("approved", "confirmed"))

    def test_empty_profile_on_gated_event(self) -> None:
        ev = self.make_event(min_mmr=3000)
        self.api.force_authenticate(self.make_user())
        resp = self._post(ev, {})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["status"], "pending_approval")
        self.assertEqual(resp.json()["unmet_requirements"], ["dota_rank_undeclared"])


class SignupRefusalReasonsTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()

    def test_400_includes_error_and_reasons(self) -> None:
        ev = self.make_event(require_steam_id=True, state=EventState.CANCELLED)
        self.api.force_authenticate(self.make_user())
        resp = self.api.post(
            f"/api/events/{ev.pk}/signup/", {"intent": "rsvp"}, format="json"
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        body = resp.json()
        self.assertIn("not accepting signups", body["error"])
        self.assertEqual([r["code"] for r in body["reasons"]], ["steam_id_missing"])
        self.assertEqual(body["reasons"][0]["severity"], "needs_approval")

    def test_400_on_eligible_user_has_empty_reasons(self) -> None:
        ev = self.make_event()
        self.api.force_authenticate(self.make_user())
        resp = self.api.post(
            f"/api/events/{ev.pk}/signup/", {"intent": "bogus"}, format="json"
        )
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()["reasons"], [])
        self.assertIn("intent", resp.json()["error"])

    def test_non_string_intent_returns_400(self) -> None:
        ev = self.make_event()
        self.api.force_authenticate(self.make_user())
        for intent in (["rsvp"], {"rsvp": True}, 1):
            with self.subTest(intent=intent):
                resp = self.api.post(
                    f"/api/events/{ev.pk}/signup/", {"intent": intent}, format="json"
                )
                self.assertEqual(resp.status_code, 400, resp.content)
                body = resp.json()
                self.assertIn("intent", body["error"])
                self.assertEqual(body["reasons"], [])


class SignupEndpointAdmissionOnceTests(EventTestCase):
    """The service is the admission choke point; the view must not pre-check."""

    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()

    def _post(self, event: Event, intent: str, **extra: object) -> object:
        return self.api.post(
            f"/api/events/{event.pk}/signup/",
            {"intent": intent, **extra},
            format="json",
        )

    def test_rsvp_evaluates_admission_once(self) -> None:
        ev = self.make_event()
        self.api.force_authenticate(self.make_user())
        with patch(
            "events.signups.admission.evaluate_signup", wraps=admission.evaluate_signup
        ) as evaluated:
            resp = self._post(ev, "rsvp")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(evaluated.call_count, 1)

    def test_tentative_evaluates_admission_once(self) -> None:
        ev = self.make_event()
        self.api.force_authenticate(self.make_user())
        with patch(
            "events.signups.admission.evaluate_signup", wraps=admission.evaluate_signup
        ) as evaluated:
            resp = self._post(ev, "tentative")
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(evaluated.call_count, 1)

    def test_closed_event_is_refused_by_the_service_only(self) -> None:
        ev = self.make_event(state=EventState.CANCELLED)
        self.api.force_authenticate(self.make_user())
        with (
            patch("events.signups.views.ensure_self_serve") as view_check,
            patch(
                "events.signups.admission.self_serve_refusal",
                wraps=admission.self_serve_refusal,
            ) as refused,
        ):
            resp = self._post(ev, "rsvp")
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("not accepting signups", resp.json()["error"])
        view_check.assert_not_called()
        self.assertEqual(refused.call_count, 1)

    def test_closed_event_refusal_writes_no_org_user_or_profile(self) -> None:
        """Guard: the refusal rolls back the membership and profile input."""
        ev = self.make_event(state=EventState.CANCELLED)
        user = CustomUser.objects.create_user(username="no_org_user", password="pw")
        self.api.force_authenticate(user)
        resp = self._post(ev, "rsvp", profile={"steam_account_id": "98765"})
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("not accepting signups", resp.json()["error"])
        self.assertFalse(OrgUser.objects.filter(user=user).exists())
        self.assertFalse(EventSignup.objects.filter(event=ev).exists())
        user.refresh_from_db()
        self.assertIsNone(user.steam_account_id)


class EventEligibilityEndpointTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()

    def _get(self, event: Event, query: str = "") -> object:
        return self.api.get(f"/api/events/{event.pk}/eligibility/{query}")

    def test_requires_authentication(self) -> None:
        self.assertEqual(self._get(self.make_event()).status_code, 403)

    def test_reports_reasons_for_request_user(self) -> None:
        ev = self.make_event(require_steam_id=True, min_mmr=3000)
        self.api.force_authenticate(self.make_user())
        resp = self._get(ev, "?intent=maybe")
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertTrue(body["admissible"])
        self.assertFalse(body["has_registered_steam_id"])
        self.assertEqual(
            [r["code"] for r in body["reasons"]],
            ["steam_id_missing", "dota_rank_undeclared"],
        )

    def test_user_without_org_user_is_not_enrolled(self) -> None:
        ev = self.make_event()
        user = CustomUser.objects.create_user(username="no_org_member", password="x")
        user.steamid = 76561198000777777
        user.save()
        self.api.force_authenticate(user)
        resp = self._get(ev)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(
            resp.json(),
            {"admissible": True, "reasons": [], "has_registered_steam_id": True},
        )
        self.assertFalse(OrgUser.objects.filter(user=user).exists())

    def test_rejects_unknown_intent(self) -> None:
        self.api.force_authenticate(self.make_user())
        self.assertEqual(self._get(self.make_event(), "?intent=rsvp").status_code, 400)


LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
ENSURE = "events.eligibility.steam.ensure_steam_account_exists"
STORED_NOT_FOUND = (
    "Steam has no account with Friend ID {id}. Check the number on your Dota 2 "
    "profile or Steam friends page and enter it again. Entering the same number "
    "checks it again."
)
NEW_NOT_FOUND = (
    "No Steam account has Friend ID {id}. Check the number on your Dota 2 "
    "profile or Steam friends page."
)
NOTICE = (
    "Steam couldn't be reached to confirm your Friend ID {id}. "
    "You're signed up; organizers will see it as unconfirmed."
)


def fake_ensure(answer: bool | None) -> Callable[..., bool | None]:
    """An ensure_steam_account_exists stand-in that leaves the cache as Steam would."""

    def ensure(account_id: int, **_kwargs: object) -> bool | None:
        if answer is None:
            cache.set(unreachable_key(account_id), True, 120)
        else:
            cache.set(cached_exists_key(account_id), answer, 900)
        return answer

    return ensure


@override_settings(STEAM_ACCOUNT_LOOKUP_ENABLED=True, CACHES=LOCMEM)
class SignupEndpointFriendIdCheckTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        self.api = APIClient()
        self.event_fid = self.make_event(require_steam_id=True)

    def member(self, account_id: int | None = None, **fields: object) -> CustomUser:
        user = self.make_user()
        if account_id is not None:
            user.steam_account_id = account_id
            for name, value in fields.items():
                setattr(user, name, value)
            user.save()
        self.api.force_authenticate(user)
        return user

    def post(
        self,
        profile: dict[str, object] | None = None,
        *,
        event: Event | None = None,
        intent: str = "rsvp",
    ) -> Any:
        return self.api.post(
            f"/api/events/{(event or self.event_fid).pk}/signup/",
            {"intent": intent, "profile": profile or {}},
            format="json",
        )

    def row(self, user: CustomUser) -> CustomUser:
        return CustomUser.objects.nocache().get(pk=user.pk)

    def signed_up(self, user: CustomUser, event: Event | None = None) -> bool:
        return EventSignup.objects.filter(
            event=event or self.event_fid, user=user
        ).exists()

    def test_stored_exists_confirms(self) -> None:
        user = self.member(830001)
        with patch(ENSURE, side_effect=fake_ensure(True)) as ensure:
            resp = self.post()
        self.assertEqual(resp.status_code, 201, resp.content)
        ensure.assert_called_once()
        body = resp.json()
        self.assertIsNone(body["friend_id_notice"])
        self.assertEqual(
            body["user_steam"],
            {
                "steam_account_id": 830001,
                "steam_account_exists_checked": True,
                "steam_account_not_found": False,
            },
        )
        self.assertIsNotNone(self.row(user).steam_account_exists_checked_at)

    def test_stored_not_found_refused(self) -> None:
        user = self.member(830002)
        with patch(ENSURE, side_effect=fake_ensure(False)):
            resp = self.post()
        self.assertEqual(resp.status_code, 400, resp.content)
        body = resp.json()
        self.assertEqual(body["code"], "steam_account_not_found")
        self.assertEqual(body["field"], "steam_account_id")
        self.assertEqual(body["error"], STORED_NOT_FOUND.format(id=830002))
        self.assertIn("reasons", body)
        self.assertIsNotNone(self.row(user).steam_account_not_found_at)
        self.assertFalse(self.signed_up(user))

    def test_stored_unreachable_admitted_with_notice(self) -> None:
        for intent in ("rsvp", "tentative"):
            with self.subTest(intent=intent):
                account_id = 830010 + len(intent)
                user = self.member(account_id)
                with patch(ENSURE, side_effect=fake_ensure(None)):
                    resp = self.post(intent=intent)
                self.assertEqual(resp.status_code, 201, resp.content)
                body = resp.json()
                self.assertEqual(body["friend_id_notice"], NOTICE.format(id=account_id))
                self.assertEqual(
                    body["user_steam"],
                    {
                        "steam_account_id": account_id,
                        "steam_account_exists_checked": False,
                        "steam_account_not_found": False,
                    },
                )
                self.assertIsNotNone(self.row(user).steam_account_lookup_failed_at)
                self.assertTrue(self.signed_up(user))

    def test_typed_exists(self) -> None:
        user = self.member()
        with patch(ENSURE, side_effect=fake_ensure(True)) as ensure:
            resp = self.post({"steam_account_id": "830020"})
        self.assertEqual(resp.status_code, 201, resp.content)
        ensure.assert_called_once()
        self.assertIsNone(resp.json()["friend_id_notice"])
        self.assertTrue(resp.json()["user_steam"]["steam_account_exists_checked"])
        row = self.row(user)
        self.assertEqual(row.steam_account_id, 830020)
        self.assertIsNotNone(row.steam_account_exists_checked_at)

    def test_typed_not_found_refused(self) -> None:
        user = self.member()
        with patch(ENSURE, side_effect=fake_ensure(False)):
            resp = self.post({"steam_account_id": "830021"})
        self.assertEqual(resp.status_code, 400, resp.content)
        body = resp.json()
        self.assertEqual(body["code"], "steam_account_not_found")
        self.assertEqual(body["field"], "steam_account_id")
        self.assertEqual(body["error"], NEW_NOT_FOUND.format(id=830021))
        self.assertIsNone(self.row(user).steam_account_id)
        self.assertFalse(self.signed_up(user))

    def test_typed_unreachable_admitted_with_notice(self) -> None:
        user = self.member()
        with patch(ENSURE, side_effect=fake_ensure(None)):
            resp = self.post({"steam_account_id": "830022"})
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(resp.json()["friend_id_notice"], NOTICE.format(id=830022))
        row = self.row(user)
        self.assertEqual(row.steam_account_id, 830022)
        self.assertIsNotNone(row.steam_account_lookup_failed_at)

    def test_typed_rate_limited_429(self) -> None:
        user = self.member()
        with patch(ENSURE, side_effect=SteamLookupRateLimited):
            resp = self.post({"steam_account_id": "830023"})
        self.assertEqual(resp.status_code, 429, resp.content)
        self.assertEqual(resp.json()["code"], "steam_lookup_rate_limited")
        self.assertEqual(resp.json()["field"], "steam_account_id")
        self.assertIsNone(self.row(user).steam_account_id)
        self.assertFalse(self.signed_up(user))

    def test_auto_approve_status_unchanged_when_unconfirmed(self) -> None:
        event = self.make_event(require_steam_id=True, game_type=GameType.DEADLOCK)
        confirmed = self.member(830030)
        with patch(ENSURE, side_effect=fake_ensure(True)):
            ok = self.post(event=event)
        unconfirmed = self.member(830031)
        with patch(ENSURE, side_effect=fake_ensure(None)):
            down = self.post(event=event)
        self.assertEqual(ok.status_code, 201, ok.content)
        self.assertEqual(down.status_code, 201, down.content)
        self.assertIn(ok.json()["status"], ("approved", "confirmed"))
        self.assertEqual(down.json()["status"], ok.json()["status"])
        self.assertIsNotNone(down.json()["friend_id_notice"])
        self.assertTrue(self.signed_up(confirmed, event))
        self.assertTrue(self.signed_up(unconfirmed, event))

    def test_flagged_member_replaces_id(self) -> None:
        user = self.member(830040, steam_account_not_found_at=timezone.now())
        with patch(ENSURE, side_effect=fake_ensure(True)):
            resp = self.post({"steam_account_id": "830041"})
        self.assertEqual(resp.status_code, 201, resp.content)
        row = self.row(user)
        self.assertEqual(row.steam_account_id, 830041)
        self.assertIsNone(row.steam_account_not_found_at)
        self.assertIsNotNone(row.steam_account_exists_checked_at)
        self.assertFalse(resp.json()["user_steam"]["steam_account_not_found"])

    def test_other_refusals_skip_lookup(self) -> None:
        closed = self.make_event(require_steam_id=True, state=EventState.UPCOMING)
        no_self_serve = self.make_event(require_steam_id=True, allow_user_signups=False)
        cases = (
            (closed, admission.NOT_ACCEPTING_MESSAGE, 830050),
            (no_self_serve, admission.SELF_SERVE_DISABLED_MESSAGE, 830051),
        )
        for event, message, account_id in cases:
            with self.subTest(message=message):
                self.member(account_id)
                with patch(ENSURE, side_effect=fake_ensure(False)) as ensure:
                    resp = self.post(event=event)
                self.assertEqual(resp.status_code, 400, resp.content)
                self.assertEqual(resp.json()["error"], message)
                self.assertNotIn("code", resp.json())
                ensure.assert_not_called()

        user = self.member(830052)
        EventSignup.objects.create(
            event=self.event_fid, user=user, status=SignupStatus.APPROVED
        )
        with patch(ENSURE, side_effect=fake_ensure(False)) as ensure:
            resp = self.post()
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(resp.json()["error"], admission.ALREADY_SIGNED_UP_MESSAGE)
        ensure.assert_not_called()
        self.assertIsNone(self.row(user).steam_account_not_found_at)

    def test_needs_approval_reason_still_checks(self) -> None:
        event = self.make_event(require_steam_id=True, min_mmr=3000)
        user = self.member(830060)
        self.assertIn(
            ReasonCode.DOTA_RANK_UNDECLARED, evaluate_signup(event, user).codes
        )
        with patch(ENSURE, side_effect=fake_ensure(False)) as ensure:
            resp = self.post(event=event)
        ensure.assert_called_once()
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(resp.json()["code"], "steam_account_not_found")
        self.assertFalse(self.signed_up(user, event))

    def test_flagged_member_unrelated_event_no_lookup(self) -> None:
        event = self.make_event()
        user = self.member(830070, steam_account_not_found_at=timezone.now())
        with patch(ENSURE, side_effect=fake_ensure(None)) as ensure:
            resp = self.post(event=event)
        self.assertEqual(resp.status_code, 201, resp.content)
        ensure.assert_not_called()
        self.assertIsNone(resp.json()["friend_id_notice"])
        self.assertTrue(resp.json()["user_steam"]["steam_account_not_found"])
        self.assertTrue(self.signed_up(user, event))


class FriendIdCheckGateTests(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.ev = self.make_event(require_steam_id=True)
        self.member = self.make_user()

    def with_status(self, status: str) -> None:
        EventSignup.objects.update_or_create(
            event=self.ev, user=self.member, defaults={"status": status}
        )

    def test_existing_signup_refusal(self) -> None:
        self.assertIsNone(admission.existing_signup_refusal(self.ev, self.member))
        cases = (
            (SignupStatus.DROPPED, DROPPED_SIGNUP_MESSAGE, DROPPED_SIGNUP_MESSAGE),
            (SignupStatus.CANCELLED, None, None),
            (SignupStatus.TENTATIVE, None, admission.ALREADY_TENTATIVE_MESSAGE),
            (SignupStatus.APPROVED, admission.ALREADY_SIGNED_UP_MESSAGE, None),
        )
        for status, main, maybe in cases:
            with self.subTest(status=status):
                self.with_status(status)
                self.assertEqual(
                    admission.existing_signup_refusal(self.ev, self.member), main
                )
                self.assertEqual(
                    admission.existing_signup_refusal(
                        self.ev, self.member, intent=Commitment.MAYBE
                    ),
                    maybe,
                )

    def test_applies_when_only_friend_id_or_approval_reasons_remain(self) -> None:
        self.assertTrue(admission.friend_id_check_applies(self.ev, self.member))
        gated = self.make_event(require_steam_id=True, min_mmr=3000)
        self.assertTrue(evaluate_signup(gated, self.member).approval)
        self.assertTrue(admission.friend_id_check_applies(gated, self.member))
        self.with_status(SignupStatus.TENTATIVE)
        self.assertTrue(admission.friend_id_check_applies(self.ev, self.member))

    def test_refusals_make_it_false(self) -> None:
        closed = self.make_event(state=EventState.UPCOMING)
        self.assertFalse(admission.friend_id_check_applies(closed, self.member))
        off = self.make_event(allow_user_signups=False)
        self.assertFalse(admission.friend_id_check_applies(off, self.member))
        self.with_status(SignupStatus.DROPPED)
        self.assertFalse(admission.friend_id_check_applies(self.ev, self.member))
        self.with_status(SignupStatus.TENTATIVE)
        self.assertFalse(
            admission.friend_id_check_applies(self.ev, self.member, Commitment.MAYBE)
        )

    def test_blocking_reason_makes_it_false(self) -> None:
        block = Reason(
            code=ReasonCode.CONDUCT_BELOW_THRESHOLD,
            severity=Severity.BLOCK,
            rule=Rule.CONDUCT_BLOCK,
            message="blocked",
        )
        with patch.object(
            admission,
            "evaluate_signup",
            return_value=EligibilityResult(reasons=(block,)),
        ):
            self.assertFalse(admission.friend_id_check_applies(self.ev, self.member))

    def test_check_needed(self) -> None:
        unrelated = self.make_event()
        self.assertFalse(friend_id_check_needed(None, self.member, self.ev))
        self.assertFalse(friend_id_check_needed(" ", self.member, self.ev))
        self.assertTrue(friend_id_check_needed("123", self.member, unrelated))
        self.member.steam_account_id = 840001
        self.member.save()
        self.assertTrue(friend_id_check_needed(None, self.member, self.ev))
        self.assertFalse(friend_id_check_needed(None, self.member, unrelated))
        self.member.steam_account_exists_checked_at = timezone.now()
        self.member.save()
        self.assertFalse(friend_id_check_needed(None, self.member, self.ev))
