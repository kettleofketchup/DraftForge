"""Sign-up windows by rank and the configurable sign-up close."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import override_settings
from rest_framework.test import APIClient

from app.models import CustomUser
from events.constants import (
    Commitment,
    EventState,
    MembershipRequirement,
    RestrictedMemberPolicy,
    SignupCloseMode,
    SignupRank,
    SignupStatus,
)
from events.eligibility.context import MembershipFacts
from events.eligibility.fixes import resolve_result
from events.eligibility_contract.reasons import (
    EligibilityResult,
    FixKind,
    Reason,
    ReasonCode,
    Rule,
    Severity,
)
from events.models import Event, EventSignup
from events.signup_schedule import open_signups_now
from events.signup_windows import closes_at, first_open_at, is_late, opens_at
from events.signups.admission import SignupRefused, decide_signup
from events.signups.lifecycle import cancel_signup, process_rsvp, staff_add_signup
from events.signups.reinstate import LATE_REINSTATE_MESSAGE, reinstate_signup
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from org.contributions.kinds import ContributionKind
from org.feature_keys import FeatureKey
from org.models import MemberRsvpRestriction, OrgFeature, OrgUser
from org.standing import ledger

NOW = datetime(2026, 12, 15, 18, 0, tzinfo=UTC)
OPEN = NOW + timedelta(hours=2)
START = NOW + timedelta(days=1)


@contextmanager
def frozen(at: datetime) -> Iterator[None]:
    with patch("django.utils.timezone.now", return_value=at):
        yield


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


@override_settings(CACHEOPS_ENABLED=False)
class SignupWindowTestCase(EventTestCase):
    staff: CustomUser
    contributor: CustomUser
    member: CustomUser

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        OrgFeature.objects.create(
            organization=cls.org, feature=str(FeatureKey.CONTRIBUTIONS), enabled=True
        )
        cls.staff = CustomUser.objects.create_user(username="win_staff", password="x")
        cls.org.staff.add(cls.staff)
        cls.contributor = CustomUser.objects.create_user(
            username="win_contributor", password="x"
        )
        ledger.award(
            org=cls.org,
            user=cls.contributor,
            kind=ContributionKind.MANUAL,
            points=3,
            occurred_at=NOW - timedelta(days=30),
        )
        cls.member = CustomUser.objects.create_user(username="win_member", password="x")

    def window_event(self, **overrides: Any) -> Event:
        fields: dict[str, Any] = {
            "scheduled_at": START,
            "signups_open_at": OPEN,
            "staff_signup_lead_minutes": 180,
            "contributor_signup_lead_minutes": 60,
            "max_players": None,
        }
        fields.update(overrides)
        with frozen(NOW):
            return self.make_event(**fields)

    def codes_at(
        self, event: Event, user: CustomUser, at: datetime, **kwargs: Any
    ) -> list[str]:
        return decide_signup(
            event,
            user,
            intent=kwargs.pop("intent", Commitment.MAIN),
            existing=None,
            now=at,
        ).result.codes


class RankWindowTests(SignupWindowTestCase):
    def test_each_rank_opens_at_its_own_time(self) -> None:
        event = self.window_event()
        staff_open = OPEN - timedelta(minutes=180)
        contributor_open = OPEN - timedelta(minutes=60)
        cases = [
            (self.staff, staff_open),
            (self.contributor, contributor_open),
            (self.member, OPEN),
        ]
        for user, opening in cases:
            with self.subTest(user=user.username):
                before = self.codes_at(event, user, opening - timedelta(seconds=1))
                self.assertEqual(before, [ReasonCode.SIGNUP_WINDOW_NOT_OPEN])
                self.assertEqual(self.codes_at(event, user, opening), [])

    def test_refusal_names_the_members_own_opening(self) -> None:
        event = self.window_event()
        for user, opening, rule in (
            (self.contributor, OPEN - timedelta(minutes=60), Rule.CONTRIBUTOR_WINDOW),
            (self.member, OPEN, Rule.NORMAL_WINDOW),
        ):
            with self.subTest(user=user.username), frozen(NOW):
                result = decide_signup(
                    event, user, intent=Commitment.MAIN, existing=None, now=NOW
                ).result
                reason = result.reasons[0]
                self.assertEqual(reason.rule, rule)
                self.assertEqual(reason.params["available_at"], _iso(opening))
                self.assertEqual(reason.fix.kind, FixKind.WAIT_UNTIL)
                self.assertEqual(reason.fix.available_at, opening)

    def test_staff_rank_covers_host_and_helpers(self) -> None:
        host = CustomUser.objects.create_user(username="win_host", password="x")
        helper = CustomUser.objects.create_user(username="win_helper", password="x")
        event = self.window_event(host=host)
        event.helpers.add(helper)
        at = OPEN - timedelta(minutes=180)
        for user in (host, helper, self.league_staff):
            with self.subTest(user=user.username):
                if user == self.league_staff:
                    event.tournament_league = self.league
                    event.save(update_fields=["tournament_league"])
                self.assertEqual(self.codes_at(event, user, at), [])

    def test_contributor_needs_points_and_the_feature(self) -> None:
        at = OPEN - timedelta(minutes=60)
        event = self.window_event(contributor_min_points=4)
        self.assertEqual(
            self.codes_at(event, self.contributor, at),
            [ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
        )
        event = self.window_event(contributor_min_points=3)
        self.assertEqual(self.codes_at(event, self.contributor, at), [])
        OrgFeature.objects.filter(organization=self.org).update(enabled=False)
        self.assertEqual(
            self.codes_at(event, self.contributor, at),
            [ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
        )

    def test_staff_who_contribute_take_the_earliest_window(self) -> None:
        ledger.award(
            org=self.org,
            user=self.staff,
            kind=ContributionKind.MANUAL,
            points=5,
            occurred_at=NOW - timedelta(days=1),
        )
        event = self.window_event(
            staff_signup_lead_minutes=30, contributor_signup_lead_minutes=90
        )
        self.assertEqual(
            self.codes_at(event, self.staff, OPEN - timedelta(minutes=90)), []
        )

    def test_without_leads_a_future_open_time_changes_nothing(self) -> None:
        event = self.window_event(
            staff_signup_lead_minutes=None, contributor_signup_lead_minutes=None
        )
        self.assertEqual(self.codes_at(event, self.member, NOW), [])

    def test_null_open_time_relies_on_the_state(self) -> None:
        open_event = self.window_event(signups_open_at=None)
        self.assertEqual(self.codes_at(open_event, self.member, NOW), [])
        upcoming = self.window_event(signups_open_at=None, state=EventState.UPCOMING)
        for user in (self.staff, self.member):
            with self.subTest(user=user.username):
                self.assertEqual(
                    self.codes_at(upcoming, user, NOW),
                    [ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS],
                )

    def test_upcoming_refusal_waits_for_the_members_window(self) -> None:
        event = self.window_event(state=EventState.UPCOMING)
        with frozen(NOW):
            result = decide_signup(
                event, self.contributor, intent=Commitment.MAIN, existing=None, now=NOW
            ).result
        self.assertEqual(result.codes, [ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS])
        self.assertEqual(
            result.reasons[0].fix.available_at, OPEN - timedelta(minutes=60)
        )

    def test_window_applies_to_maybe_too(self) -> None:
        event = self.window_event()
        self.assertEqual(
            self.codes_at(event, self.member, NOW, intent=Commitment.MAYBE),
            [ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
        )

    def test_staff_placement_ignores_windows(self) -> None:
        event = self.window_event()
        with frozen(NOW):
            signup = staff_add_signup(
                event,
                self.member,
                actor=SYSTEM,
                acknowledged_codes=["signup_window_not_open"],
                reason="Early seat",
            )
        self.assertNotEqual(signup.status, SignupStatus.WAITLISTED)
        self.assertEqual(signup.unmet_requirements, [])

    def test_offsets_are_absolute_across_dst(self) -> None:
        tz = ZoneInfo("America/New_York")
        start = datetime(2026, 11, 2, 19, 0, tzinfo=tz)
        event = self.window_event(
            scheduled_at=start,
            signups_open_at=start.astimezone(UTC) - timedelta(hours=48),
            staff_signup_lead_minutes=24 * 60,
        )
        staff_open = opens_at(event, (SignupRank.STAFF, SignupRank.NORMAL))
        assert staff_open is not None
        self.assertEqual(start - staff_open, timedelta(hours=72))
        # 19:00 EST start; the window opens 72 real hours earlier, 20:00 EDT.
        self.assertEqual(staff_open.astimezone(tz).hour, 20)
        self.assertEqual(first_open_at(event), staff_open)
        deadline = self.window_event(
            scheduled_at=datetime(2026, 11, 1, 3, 0, tzinfo=tz),
            signup_deadline_hours=3,
        )
        closed = closes_at(deadline)
        assert closed is not None
        self.assertEqual(deadline.scheduled_at - closed, timedelta(hours=3))


class SignupCloseTests(SignupWindowTestCase):
    def close_event(self, mode: str, state: str, **overrides: Any) -> Event:
        return self.window_event(
            signups_open_at=NOW - timedelta(days=1),
            staff_signup_lead_minutes=None,
            contributor_signup_lead_minutes=None,
            signup_close_mode=mode,
            state=state,
            **overrides,
        )

    def test_accepting_states_by_close_mode(self) -> None:
        expected = {
            SignupCloseMode.ROLL_CALL: {EventState.SIGNUPS_OPEN},
            SignupCloseMode.START: {EventState.SIGNUPS_OPEN, EventState.ROLL_CALL},
            SignupCloseMode.END: {
                EventState.SIGNUPS_OPEN,
                EventState.ROLL_CALL,
                EventState.IN_PROGRESS,
            },
        }
        for mode, states in expected.items():
            for state in EventState:
                with self.subTest(mode=mode, state=state):
                    event = self.close_event(mode, state)
                    codes = self.codes_at(event, self.member, NOW)
                    if state in states:
                        self.assertEqual(codes, [])
                    else:
                        self.assertEqual(
                            codes, [ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS]
                        )

    def test_start_mode_closes_at_the_start(self) -> None:
        event = self.close_event(SignupCloseMode.START, EventState.ROLL_CALL)
        self.assertEqual(
            self.codes_at(event, self.member, START - timedelta(seconds=1)), []
        )
        result = decide_signup(
            event, self.member, intent=Commitment.MAIN, existing=None, now=START
        ).result
        self.assertEqual(result.codes, [ReasonCode.SIGNUP_WINDOW_CLOSED])
        self.assertEqual(result.reasons[0].rule, Rule.SIGNUP_CLOSES)
        self.assertEqual(result.reasons[0].params["closed_at"], _iso(START))

    def test_end_mode_uses_ends_at_or_the_state(self) -> None:
        ends = START + timedelta(hours=3)
        event = self.close_event(
            SignupCloseMode.END, EventState.IN_PROGRESS, ends_at=ends
        )
        self.assertEqual(
            self.codes_at(event, self.member, ends - timedelta(seconds=1)), []
        )
        self.assertEqual(
            self.codes_at(event, self.member, ends),
            [ReasonCode.SIGNUP_WINDOW_CLOSED],
        )
        open_ended = self.close_event(SignupCloseMode.END, EventState.IN_PROGRESS)
        self.assertIsNone(closes_at(open_ended))
        self.assertEqual(
            self.codes_at(open_ended, self.member, START + timedelta(days=3)), []
        )

    def test_deadline_is_enforced_and_the_narrower_close_wins(self) -> None:
        for mode in SignupCloseMode:
            with self.subTest(mode=mode):
                event = self.close_event(
                    mode,
                    EventState.SIGNUPS_OPEN,
                    signup_deadline_hours=2,
                    ends_at=START + timedelta(hours=3),
                )
                deadline = START - timedelta(hours=2)
                self.assertEqual(closes_at(event), deadline)
                self.assertEqual(
                    self.codes_at(event, self.member, deadline - timedelta(seconds=1)),
                    [],
                )
                self.assertEqual(
                    self.codes_at(event, self.member, deadline),
                    [ReasonCode.SIGNUP_WINDOW_CLOSED],
                )

    def test_closed_reason_offers_only_contact_fixes(self) -> None:
        event = self.close_event(
            SignupCloseMode.ROLL_CALL, EventState.SIGNUPS_OPEN, signup_deadline_hours=48
        )
        result = decide_signup(
            event, self.member, intent=Commitment.MAIN, existing=None, now=NOW
        ).result
        kinds = {fix.kind for fix in result.reasons[0].fixes}
        self.assertNotIn(FixKind.WAIT_UNTIL, kinds)


class LateSignupTests(SignupWindowTestCase):
    def late_event(self, state: str, mode: str = SignupCloseMode.END) -> Event:
        return self.window_event(
            signups_open_at=NOW - timedelta(days=1),
            staff_signup_lead_minutes=None,
            contributor_signup_lead_minutes=None,
            signup_close_mode=mode,
            state=state,
        )

    def test_late_signups_join_the_waitlist(self) -> None:
        for state in (EventState.ROLL_CALL, EventState.IN_PROGRESS):
            with self.subTest(state=state):
                event = self.late_event(state)
                user = self.make_user()
                with frozen(NOW):
                    signup = process_rsvp(event, user, actor=SYSTEM)
                self.assertEqual(signup.status, SignupStatus.WAITLISTED)
                self.assertTrue(signup.joined_late)

    def test_past_start_while_open(self) -> None:
        after_start = START + timedelta(minutes=5)
        default = self.late_event(EventState.SIGNUPS_OPEN, SignupCloseMode.ROLL_CALL)
        end_mode = self.late_event(EventState.SIGNUPS_OPEN)
        self.assertFalse(is_late(default, after_start))
        self.assertTrue(is_late(end_mode, after_start))
        with frozen(after_start):
            seated = process_rsvp(default, self.make_user(), actor=SYSTEM)
            waiting = process_rsvp(end_mode, self.make_user(), actor=SYSTEM)
        self.assertNotEqual(seated.status, SignupStatus.WAITLISTED)
        self.assertEqual(waiting.status, SignupStatus.WAITLISTED)

    def test_late_signups_are_not_promoted_while_the_event_runs(self) -> None:
        event = self.late_event(EventState.SIGNUPS_OPEN)
        early = self.make_user()
        with frozen(NOW):
            seated = process_rsvp(event, early, actor=SYSTEM)
        Event.objects.filter(pk=event.pk).update(state=EventState.ROLL_CALL)
        event.refresh_from_db()
        with frozen(NOW):
            late = process_rsvp(event, self.make_user(), actor=SYSTEM)
            cancel_signup(seated, actor=SYSTEM)
        late.refresh_from_db()
        self.assertEqual(late.status, SignupStatus.WAITLISTED)

    def test_member_reinstate_is_refused_while_late(self) -> None:
        event = self.late_event(EventState.SIGNUPS_OPEN, SignupCloseMode.START)
        user = self.make_user()
        with frozen(NOW):
            signup = process_rsvp(event, user, actor=SYSTEM)
            cancel_signup(signup, actor=SYSTEM)
        Event.objects.filter(pk=event.pk).update(state=EventState.ROLL_CALL)
        signup.refresh_from_db()
        with frozen(NOW), self.assertRaisesMessage(ValueError, LATE_REINSTATE_MESSAGE):
            reinstate_signup(signup, actor=SYSTEM, for_staff_placement=False)

    def test_member_reinstate_is_refused_past_the_start_while_open(self) -> None:
        event = self.late_event(EventState.SIGNUPS_OPEN)
        user = self.make_user()
        with frozen(NOW):
            signup = process_rsvp(event, user, actor=SYSTEM)
            cancel_signup(signup, actor=SYSTEM)
        signup.refresh_from_db()
        after_start = event.scheduled_at + timedelta(minutes=1)
        with (
            frozen(after_start),
            self.assertRaisesMessage(ValueError, LATE_REINSTATE_MESSAGE),
        ):
            reinstate_signup(signup, actor=SYSTEM, for_staff_placement=False)

    def test_refused_late_signup_writes_nothing(self) -> None:
        event = self.late_event(EventState.ROLL_CALL, SignupCloseMode.ROLL_CALL)
        user = self.make_user()
        with frozen(NOW), self.assertRaises(SignupRefused):
            process_rsvp(event, user, actor=SYSTEM)
        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())


class FirstOpenAndManualOpenTests(SignupWindowTestCase):
    def test_first_open_tracks_open_time_and_leads(self) -> None:
        event = self.window_event()
        self.assertEqual(event.signups_first_open_at, OPEN - timedelta(minutes=180))
        event.staff_signup_lead_minutes = None
        event.save(update_fields=["staff_signup_lead_minutes"])
        event.refresh_from_db()
        self.assertEqual(event.signups_first_open_at, OPEN - timedelta(minutes=60))
        event.signups_open_at = None
        event.save(update_fields=["signups_open_at"])
        event.refresh_from_db()
        self.assertIsNone(event.signups_first_open_at)

    def test_manual_open_starts_the_normal_window_now(self) -> None:
        for open_at, expected in (
            (None, NOW),
            (OPEN, NOW),
            (NOW - timedelta(hours=1), NOW - timedelta(hours=1)),
        ):
            with self.subTest(open_at=open_at):
                event = self.window_event(
                    state=EventState.UPCOMING, signups_open_at=open_at
                )
                with frozen(NOW):
                    open_signups_now(event, NOW)
                event.refresh_from_db()
                self.assertEqual(event.state, EventState.SIGNUPS_OPEN)
                self.assertEqual(event.signups_open_at, expected)
                self.assertEqual(self.codes_at(event, self.member, NOW), [])

    def test_manual_open_writes_nothing_when_it_cannot_open(self) -> None:
        event = self.window_event(state=EventState.IN_PROGRESS)
        with self.assertRaises(ValueError):
            open_signups_now(event, NOW)
        event.refresh_from_db()
        self.assertEqual(event.signups_open_at, OPEN)


class WaitUntilFixTests(SignupWindowTestCase):
    def test_window_reason_waits_even_while_signups_are_open(self) -> None:
        event = self.window_event()
        reason = Reason(
            ReasonCode.SIGNUP_WINDOW_NOT_OPEN,
            Severity.BLOCK,
            Rule.NORMAL_WINDOW,
            "x",
            params={"available_at": _iso(OPEN)},
        )
        with frozen(NOW):
            resolved = resolve_result(EligibilityResult((reason,)), event)
        self.assertEqual(resolved.reasons[0].fix.kind, FixKind.WAIT_UNTIL)
        self.assertEqual(resolved.reasons[0].fix.available_at, OPEN)


class MembershipBeforeWindowTests(SignupWindowTestCase):
    def members_only_window(self, **overrides: Any) -> Event:
        return self.window_event(
            membership_requirement=MembershipRequirement.ORG_MEMBER, **overrides
        )

    def test_non_member_is_refused_as_non_member_before_the_window(self) -> None:
        event = self.members_only_window()
        result = decide_signup(
            event,
            self.member,
            intent=Commitment.MAIN,
            existing=None,
            membership=MembershipFacts(org_member=False),
            now=OPEN - timedelta(seconds=1),
        ).result
        self.assertEqual(
            result.codes,
            [ReasonCode.NOT_A_MEMBER, ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
        )
        self.assertEqual(result.blocking[0].code, ReasonCode.NOT_A_MEMBER)
        self.assertNotEqual(result.reasons[0].fix.kind, FixKind.WAIT_UNTIL)

    def test_non_member_is_refused_as_non_member_after_the_close(self) -> None:
        event = self.members_only_window(
            signups_open_at=NOW - timedelta(days=1),
            staff_signup_lead_minutes=None,
            contributor_signup_lead_minutes=None,
            signup_deadline_hours=48,
        )
        result = decide_signup(
            event,
            self.member,
            intent=Commitment.MAIN,
            existing=None,
            membership=MembershipFacts(org_member=False),
            now=NOW,
        ).result
        self.assertEqual(
            result.codes, [ReasonCode.NOT_A_MEMBER, ReasonCode.SIGNUP_WINDOW_CLOSED]
        )

    def test_process_rsvp_refuses_with_the_membership_message(self) -> None:
        event = self.members_only_window()
        user = CustomUser.objects.create_user(username="win_outsider", password="x")
        with (
            frozen(OPEN - timedelta(seconds=1)),
            self.assertRaises(SignupRefused) as refused,
        ):
            process_rsvp(event, user, actor=SYSTEM)
        self.assertEqual(
            refused.exception.result.blocking[0].code, ReasonCode.NOT_A_MEMBER
        )
        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())

    def test_member_outside_their_window_is_told_to_wait(self) -> None:
        event = self.members_only_window()
        OrgUser.objects.create(organization=self.org, user=self.member)
        with frozen(OPEN - timedelta(seconds=1)):
            result = decide_signup(
                event,
                self.member,
                intent=Commitment.MAIN,
                existing=None,
                membership=MembershipFacts(org_member=True),
            ).result
        self.assertEqual(result.codes, [ReasonCode.SIGNUP_WINDOW_NOT_OPEN])
        self.assertEqual(result.reasons[0].fix.kind, FixKind.WAIT_UNTIL)

    def test_eligibility_preview_reports_membership_then_window(self) -> None:
        event = self.members_only_window()
        api = APIClient()
        api.force_authenticate(self.member)
        with frozen(OPEN - timedelta(seconds=1)):
            response = api.get(f"/api/events/{event.pk}/eligibility/")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["admissible"])
        self.assertEqual(
            [r["code"] for r in response.data["reasons"]],
            [ReasonCode.NOT_A_MEMBER, ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
        )


class WindowRestrictionTests(SignupWindowTestCase):
    def restricted_event(self, policy: str, **overrides: Any) -> Event:
        event = self.window_event(restricted_member_policy=policy, **overrides)
        org_user, _ = OrgUser.objects.get_or_create(
            organization=self.org, user=self.member
        )
        MemberRsvpRestriction.objects.get_or_create(
            org_user=org_user,
            defaults={"reason": "Late cancels", "created_by": self.staff},
        )
        return event

    def result_at(
        self, event: Event, at: datetime, intent: Commitment = Commitment.MAIN
    ) -> EligibilityResult:
        with frozen(at):
            return decide_signup(
                event, self.member, intent=intent, existing=None, now=at
            ).result

    @staticmethod
    def fix_kinds(result: EligibilityResult) -> set[str]:
        return {f.kind for r in result.reasons for f in r.fixes}

    def test_maybe_is_not_a_way_around_a_closed_window(self) -> None:
        event = self.restricted_event(RestrictedMemberPolicy.MAYBE_ONLY)
        result = self.result_at(event, NOW)
        self.assertEqual(
            result.codes,
            [ReasonCode.SIGNUP_WINDOW_NOT_OPEN, ReasonCode.RSVP_RESTRICTED],
        )
        self.assertNotIn(FixKind.SIGN_UP_MAYBE, self.fix_kinds(result))
        self.assertEqual(
            self.result_at(event, NOW, Commitment.MAYBE).codes,
            [ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
        )

    def test_maybe_is_offered_once_the_window_opens(self) -> None:
        event = self.restricted_event(RestrictedMemberPolicy.MAYBE_ONLY)
        result = self.result_at(event, OPEN)
        self.assertEqual(result.codes, [ReasonCode.RSVP_RESTRICTED])
        self.assertIn(FixKind.SIGN_UP_MAYBE, self.fix_kinds(result))
        self.assertEqual(self.result_at(event, OPEN, Commitment.MAYBE).codes, [])

    def test_block_restriction_outranks_the_window(self) -> None:
        event = self.restricted_event(RestrictedMemberPolicy.BLOCK)
        for intent in Commitment:
            with self.subTest(intent=intent):
                result = self.result_at(event, NOW, intent)
                self.assertEqual(
                    result.codes,
                    [ReasonCode.RSVP_RESTRICTED, ReasonCode.SIGNUP_WINDOW_NOT_OPEN],
                )
                self.assertNotIn(FixKind.SIGN_UP_MAYBE, self.fix_kinds(result))

    def test_closed_sign_ups_refuse_maybe_too(self) -> None:
        event = self.restricted_event(
            RestrictedMemberPolicy.MAYBE_ONLY,
            signups_open_at=NOW - timedelta(days=1),
            staff_signup_lead_minutes=None,
            contributor_signup_lead_minutes=None,
            signup_close_mode=SignupCloseMode.START,
        )
        after_start = START + timedelta(minutes=1)
        result = self.result_at(event, after_start)
        self.assertIn(ReasonCode.SIGNUP_WINDOW_CLOSED, result.codes)
        self.assertNotIn(FixKind.SIGN_UP_MAYBE, self.fix_kinds(result))
        self.assertEqual(
            self.result_at(event, after_start, Commitment.MAYBE).codes,
            [ReasonCode.SIGNUP_WINDOW_CLOSED],
        )
