"""On-behalf sign-ups (#507): a member signs up another member."""

import itertools
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest import mock

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser, GameType
from events.constants import (
    ActorRole,
    Commitment,
    MembershipRequirement,
    SignupAction,
    SignupMeans,
    SignupStatus,
)
from events.discord.components import build_announcement_components
from events.eligibility.context import MembershipFacts
from events.models import Event, EventSignup, SignupLedgerEntry
from events.schemas import EventTaskSchema
from events.signups.admission import SignupRefused, decide_on_behalf
from events.signups.ledger import SignupActor
from events.signups.lifecycle import process_rsvp
from events.tests.base import EventTestCase
from notifications.renderers.rsvp import on_behalf_receipt
from notifications.tasks import send_signup_receipt
from notifications.tests.fakes import plan_everyone
from org.models import OrgUser
from org.models_profiles import PlayerDotaProfile

TOKEN = "test-internal-token"
ENQUEUE = "notifications.signup_receipts.send_signup_receipt.delay"
NOW = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
OPEN = NOW + timedelta(hours=2)

_ids = itertools.count(1)


@contextmanager
def frozen(at: datetime) -> Iterator[None]:
    with mock.patch("django.utils.timezone.now", return_value=at):
        yield


def web(user: CustomUser) -> SignupActor:
    return SignupActor(user=user, role=ActorRole.MEMBER, means=SignupMeans.WEB)


@override_settings(CACHEOPS_ENABLED=False, INTERNAL_SERVICE_TOKEN=TOKEN)
class OnBehalfTestCase(EventTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.actor = self.member(nickname="Actor Ann")
        self.target = self.member(nickname="Target Tom")

    def member(
        self,
        *,
        nickname: str | None = None,
        profile: bool = True,
        join: bool = True,
        steam: bool = True,
    ) -> CustomUser:
        n = next(_ids)
        user = CustomUser.objects.create_user(username=f"ob_{n}", password="x")
        user.nickname = nickname or f"Member {n}"
        user.discordId = f"30000000000000{n:04d}"
        if steam:
            user.steam_account_id = 400_000_000 + n
        user.save()
        if join:
            org_user, _ = OrgUser.objects.get_or_create(
                user=user, organization=self.org
            )
            if profile:
                PlayerDotaProfile.objects.create(
                    org_user=org_user,
                    rank_status="active",
                    rank_declared_at=timezone.now(),
                    rank_medal="Legend",
                    pos_1=True,
                )
        return user

    def on_behalf_event(self, **overrides: Any) -> Event:
        fields: dict[str, Any] = {
            "allow_on_behalf_signups": True,
            "game_type": GameType.DOTA2,
        }
        fields.update(overrides)
        return self.make_event(**fields)

    def refused_codes(self, event: Event, **kwargs: Any) -> list[str]:
        with self.assertRaises(SignupRefused) as ctx:
            process_rsvp(
                event,
                kwargs.pop("target", self.target),
                actor=kwargs.pop("actor", web(self.actor)),
                **kwargs,
            )
        return ctx.exception.result.codes

    def entries(self, event: Event) -> list[SignupLedgerEntry]:
        return list(
            SignupLedgerEntry.objects.filter(event=event)
            .exclude(action=SignupAction.BACKFILLED)
            .order_by("pk")
        )


class OnBehalfAdmissionTests(OnBehalfTestCase):
    def test_member_signs_up_an_eligible_member(self) -> None:
        event = self.on_behalf_event()
        signup = process_rsvp(event, self.target, actor=web(self.actor))
        self.assertEqual(signup.user_id, self.target.pk)
        self.assertEqual(signup.status, SignupStatus.APPROVED)
        [entry] = self.entries(event)
        self.assertEqual(
            (
                entry.subject_user_id,
                entry.actor_user_id,
                entry.means,
                entry.on_behalf,
            ),
            (self.target.pk, self.actor.pk, SignupMeans.WEB, True),
        )

    def test_setting_off_refuses_with_the_reason(self) -> None:
        event = self.on_behalf_event(allow_on_behalf_signups=False)
        self.assertEqual(self.refused_codes(event), ["on_behalf_disabled"])
        self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_non_member_actor_is_refused_without_the_targets_reasons(self) -> None:
        event = self.on_behalf_event(require_steam_id=True)
        outsider = self.member(join=False)
        target = self.member(profile=False, steam=False)
        codes = self.refused_codes(event, actor=web(outsider), target=target)
        self.assertEqual(codes, ["actor_not_member"])
        self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_actor_must_pass_the_membership_requirement(self) -> None:
        event = self.on_behalf_event(
            membership_requirement=MembershipRequirement.DISCORD_ROLE,
            membership_discord_role_ids=["111"],
        )

        def facts(role: str) -> MembershipFacts:
            return MembershipFacts(
                org_member=True, in_guild=True, role_ids=frozenset({role})
            )

        codes = self.refused_codes(
            event, membership=facts("111"), actor_membership=facts("222")
        )
        self.assertEqual(codes, ["actor_not_member"])
        process_rsvp(
            event,
            self.target,
            actor=web(self.actor),
            membership=facts("111"),
            actor_membership=facts("111"),
        )
        self.assertTrue(
            EventSignup.objects.filter(event=event, user=self.target).exists()
        )

    def test_ineligible_target_is_refused_with_their_reasons(self) -> None:
        event = self.on_behalf_event(
            membership_requirement=MembershipRequirement.ORG_MEMBER
        )
        outsider = self.member(join=False)
        with self.assertRaises(SignupRefused) as ctx:
            process_rsvp(event, outsider, actor=web(self.actor))
        self.assertIn("not_a_member", ctx.exception.result.codes)
        fixes = [f.kind for r in ctx.exception.result.reasons for f in r.fixes]
        self.assertNotIn("join_org", fixes)
        self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_incomplete_profile_tells_the_target_what_to_complete(self) -> None:
        event = self.on_behalf_event(require_steam_id=True)
        target = self.member(nickname="Paula", profile=False, steam=False)
        with self.assertRaises(SignupRefused) as ctx:
            process_rsvp(event, target, actor=web(self.actor))
        result = ctx.exception.result
        self.assertEqual(
            sorted(result.codes), ["profile_incomplete", "steam_id_missing"]
        )
        for reason in result.reasons:
            self.assertEqual(reason.severity, "block")
            self.assertIn("Paula", reason.message)
            self.assertNotIn(
                "update_profile", [f.kind for f in reason.fixes], reason.code
            )
        self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_held_reasons_still_admit_pending(self) -> None:
        event = self.on_behalf_event(require_mmr_verified=True)
        signup = process_rsvp(event, self.target, actor=web(self.actor))
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)

    def test_a_member_cannot_be_signed_up_twice(self) -> None:
        event = self.on_behalf_event()
        process_rsvp(event, self.target, actor=web(self.actor))
        self.assertEqual(self.refused_codes(event), ["already_signed_up"])
        self.assertEqual(EventSignup.objects.filter(event=event).count(), 1)

    def test_self_signup_is_unchanged_when_the_setting_is_off(self) -> None:
        event = self.on_behalf_event(allow_on_behalf_signups=False)
        signup = process_rsvp(event, self.actor, actor=web(self.actor))
        self.assertFalse(self.entries(event)[0].on_behalf)
        self.assertEqual(signup.user_id, self.actor.pk)

    def test_staff_adds_are_not_on_behalf(self) -> None:
        event = self.on_behalf_event(allow_on_behalf_signups=False)
        staff = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )
        with (
            mock.patch(ENQUEUE) as delay,
            self.captureOnCommitCallbacks(execute=True),
        ):
            signup = process_rsvp(event, self.target, actor=staff)
        self.assertEqual(signup.user_id, self.target.pk)
        self.assertNotIn("source", delay.call_args.kwargs)


class OnBehalfWindowTests(OnBehalfTestCase):
    def test_windows_follow_the_targets_rank(self) -> None:
        staff = self.member(nickname="Staffer")
        self.org.staff.add(staff)
        with frozen(NOW):
            event = self.on_behalf_event(
                scheduled_at=NOW + timedelta(days=1),
                signups_open_at=OPEN,
                staff_signup_lead_minutes=180,
            )
        between = OPEN - timedelta(minutes=60)
        with frozen(between):
            codes = self.refused_codes(event, actor=web(staff))
            self.assertEqual(codes, ["signup_window_not_open"])
            signup = process_rsvp(event, staff, actor=web(self.actor))
        self.assertEqual(signup.user_id, staff.pk)


class DecideOnBehalfTests(OnBehalfTestCase):
    def test_preview_matches_admission_and_writes_nothing(self) -> None:
        event = self.on_behalf_event(require_steam_id=True)
        target = self.member(steam=False)
        decision = decide_on_behalf(
            event, self.actor, target, intent=Commitment.MAIN, existing=None
        )
        self.assertFalse(decision.admissible)
        self.assertEqual(decision.result.codes, ["steam_id_missing"])
        ok = decide_on_behalf(
            event, self.actor, self.target, intent=Commitment.MAIN, existing=None
        )
        self.assertTrue(ok.admissible)
        self.assertFalse(EventSignup.objects.filter(event=event).exists())


class OnBehalfNoticeTests(OnBehalfTestCase):
    def test_target_is_told_who_signed_them_up(self) -> None:
        event = self.on_behalf_event(name="Friday Inhouse")
        for actor in (web(self.actor), SignupActor.discord(self.actor)):
            target = self.member()
            with (
                self.subTest(means=actor.means),
                mock.patch(ENQUEUE) as delay,
                self.captureOnCommitCallbacks(execute=True),
            ):
                process_rsvp(event, target, actor=actor)
            kwargs = delay.call_args.kwargs
            self.assertEqual(kwargs["user_id"], target.pk)
            self.assertEqual(kwargs["source"], "on_behalf")
            self.assertIn("Actor Ann", kwargs["content"])
            self.assertIn("Friday Inhouse", kwargs["content"])

    def test_notice_text_names_the_actor_and_pending_state(self) -> None:
        event = self.on_behalf_event(name="Evt")
        text = on_behalf_receipt(event, SignupStatus.PENDING_APPROVAL, "Ann")
        self.assertIn("**Ann** signed you up for **Evt**", text)
        self.assertIn("pending staff approval", text)

    def test_task_uses_the_on_behalf_key(self) -> None:
        sent: list[Any] = []
        with (
            plan_everyone({7: "555"}),
            mock.patch(
                "notifications.dispatch.send_dm",
                side_effect=lambda request, **_: sent.append(request)
                or mock.MagicMock(status="sent", auth_rejected=False),
            ),
        ):
            send_signup_receipt(
                "rsvp.signup_receipt", 7, 31, "a1", "signed_up", "hi", "on_behalf"
            )
        [request] = sent
        self.assertEqual(request.idempotency_key, "signup_confirmation:on_behalf:a1")
        self.assertEqual(request.context["source"], "on_behalf")


class OnBehalfWebTests(OnBehalfTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()
        self.api.force_authenticate(self.actor)

    def post(self, event: Event, body: dict[str, Any]) -> Any:
        return self.api.post(f"/api/events/{event.pk}/signup/", body, format="json")

    def test_signs_up_the_target_and_ignores_the_profile_patch(self) -> None:
        event = self.on_behalf_event()
        resp = self.post(
            event,
            {
                "intent": "rsvp",
                "on_behalf_of": self.target.pk,
                "profile": {"steam_account_id": "123"},
            },
        )
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["user"], self.target.pk)
        self.assertIsNone(resp.data["user_steam"])
        self.target.refresh_from_db()
        self.assertNotEqual(self.target.steam_account_id, 123)
        [entry] = self.entries(event)
        self.assertEqual((entry.actor_user_id, entry.on_behalf), (self.actor.pk, True))

    def test_refusal_carries_the_targets_reasons_and_creates_nothing(self) -> None:
        event = self.on_behalf_event()
        target = self.member(profile=False)
        resp = self.post(event, {"intent": "rsvp", "on_behalf_of": target.pk})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(
            [r["code"] for r in resp.data["reasons"]], ["profile_incomplete"]
        )
        self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_setting_off_is_refused(self) -> None:
        event = self.on_behalf_event(allow_on_behalf_signups=False)
        resp = self.post(event, {"intent": "rsvp", "on_behalf_of": self.target.pk})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.data["reasons"][0]["code"], "on_behalf_disabled")

    def test_bad_requests(self) -> None:
        event = self.on_behalf_event()
        cases = [
            ({"intent": "tentative", "on_behalf_of": self.target.pk}, 400),
            ({"intent": "rsvp", "on_behalf_of": 99_999_999}, 404),
            ({"intent": "rsvp", "on_behalf_of": "nope"}, 400),
        ]
        for body, code in cases:
            with self.subTest(body=body):
                self.assertEqual(self.post(event, body).status_code, code)
        self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_own_pk_is_a_normal_signup(self) -> None:
        event = self.on_behalf_event(allow_on_behalf_signups=False)
        resp = self.post(event, {"intent": "rsvp", "on_behalf_of": self.actor.pk})
        self.assertEqual(resp.status_code, 201, resp.data)
        self.assertEqual(resp.data["user"], self.actor.pk)

    def test_eligibility_preview_for_the_target(self) -> None:
        event = self.on_behalf_event()
        target = self.member(profile=False)
        url = f"/api/events/{event.pk}/eligibility/"
        resp = self.api.get(url, {"on_behalf_of": target.pk})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.data["admissible"])
        self.assertEqual(
            [r["code"] for r in resp.data["reasons"]], ["profile_incomplete"]
        )
        ok = self.api.get(url, {"on_behalf_of": self.target.pk})
        self.assertTrue(ok.data["admissible"])


class OnBehalfDiscordTests(OnBehalfTestCase):
    URL = "/api/internal/discord/on-behalf-signup/"

    def setUp(self) -> None:
        super().setUp()
        self.api = APIClient()
        self.api.credentials(HTTP_X_INTERNAL_TOKEN=TOKEN)

    def post(self, event: Event, target_discord_id: str, **extra: Any) -> Any:
        body = {
            "event_id": event.pk,
            "actor_discord_id": self.actor.discordId,
            "target_discord_id": target_discord_id,
            **extra,
        }
        return self.api.post(self.URL, body, format="json")

    def test_signs_up_the_selected_member(self) -> None:
        event = self.on_behalf_event()
        resp = self.post(event, self.target.discordId, target_role_ids=["1"])
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["action"], "signed_up")
        self.assertEqual(resp.data["target_name"], "Target Tom")
        [entry] = self.entries(event)
        self.assertEqual(
            (entry.subject_user_id, entry.actor_user_id, entry.means, entry.on_behalf),
            (self.target.pk, self.actor.pk, SignupMeans.DISCORD_BUTTON, True),
        )

    def test_refusals(self) -> None:
        event = self.on_behalf_event()
        incomplete = self.member(nickname="Ivy", profile=False)
        cases = [
            ("40000000000000001", "account_unknown", None),
            (incomplete.discordId, "profile_incomplete", "Ivy"),
        ]
        for discord_id, code, name in cases:
            with self.subTest(code=code):
                resp = self.post(event, discord_id)
                self.assertEqual(resp.data["action"], "refused")
                self.assertEqual(resp.data["reasons"][0]["code"], code)
                self.assertEqual(resp.data["target_name"], name)
        self.assertFalse(EventSignup.objects.filter(event=event).exists())

    def test_actor_without_standing_is_refused(self) -> None:
        event = self.on_behalf_event()
        OrgUser.objects.filter(user=self.actor).delete()
        resp = self.post(event, self.target.discordId)
        self.assertEqual(resp.data["reasons"][0]["code"], "actor_not_member")
        off = self.on_behalf_event(allow_on_behalf_signups=False)
        resp = self.post(off, self.target.discordId)
        self.assertEqual(resp.data["reasons"][0]["code"], "on_behalf_disabled")

    def test_selecting_yourself_points_at_sign_up(self) -> None:
        event = self.on_behalf_event()
        resp = self.post(event, self.actor.discordId)
        self.assertEqual(resp.data["action"], "error")

    def test_signup_post_shows_the_button_only_when_on(self) -> None:
        def ids(event: Event) -> list[str]:
            schema = EventTaskSchema.model_validate(
                {
                    "id": event.pk,
                    "name": event.name,
                    "state": event.state,
                    "scheduled_at": event.scheduled_at,
                    "allow_on_behalf_signups": event.allow_on_behalf_signups,
                }
            )
            return [
                c["custom_id"]
                for row in build_announcement_components(schema)
                for c in row["components"]
            ]

        on = self.on_behalf_event()
        off = self.on_behalf_event(allow_on_behalf_signups=False)
        self.assertIn(f"event_on_behalf:{on.pk}", ids(on))
        self.assertNotIn(f"event_on_behalf:{off.pk}", ids(off))
