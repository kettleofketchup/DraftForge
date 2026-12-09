from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from events.eligibility.fixes import resolve_fix, resolve_reason, resolve_result
from events.eligibility_contract.reasons import (
    EligibilityResult,
    FixKind,
    Reason,
    Severity,
)


@override_settings(SITE_URL="https://events.example.test/")
class EligibilityFixTests(SimpleTestCase):
    def event(self, **kwargs: Any) -> Any:
        values = dict(
            pk=7,
            state="upcoming",
            host=SimpleNamespace(pk=4, discordId="123456789012345678"),
            organization=SimpleNamespace(
                owner=SimpleNamespace(pk=5, discordId=None),
                discord_server_id="223456789012345678",
            ),
            refusal_fix_channel_id="323456789012345678",
            refusal_fix_label="Rank help",
            refusal_fix_host_fallback=True,
        )
        return SimpleNamespace(**(values | kwargs))

    def reason(self, code: str, **params: Any) -> Reason:
        return Reason(
            code,
            Severity.NEEDS_APPROVAL,
            "historical-rule",
            "Historical message",
            params=params,
        )

    def test_all_reason_families(self) -> None:
        cases = {
            "steam_id_missing": FixKind.LINK_STEAM,
            "profile_incomplete": FixKind.UPDATE_PROFILE,
            "already_signed_up": FixKind.VIEW_EVENT,
        }
        for code in (
            "mmr_unverified",
            "dota_rank_undeclared",
            "rank_type_disallowed",
            "rank_screenshot_missing",
            "battlecup_screenshot_missing",
            "below_min_mmr",
            "conduct_below_threshold",
            "user_signups_disabled",
            "signup_dropped",
            "unknown",
        ):
            cases[code] = FixKind.OPEN_TICKET
        for code, kind in cases.items():
            with self.subTest(code=code):
                self.assertEqual(
                    resolve_fix(self.reason(code), self.event()).kind, kind
                )
        steam = resolve_fix(self.reason("steam_id_missing"), self.event())
        self.assertEqual(
            (steam.url, steam.label),
            ("https://events.example.test/edit-profile", "Add your Steam ID"),
        )
        self.assertEqual(
            resolve_fix(self.reason("profile_incomplete"), self.event()).url,
            "https://events.example.test/profile",
        )
        self.assertEqual(
            resolve_fix(self.reason("already_signed_up"), self.event()).url,
            "https://events.example.test/events/7",
        )

    def test_contact_precedence_matrix(self) -> None:
        for channel in ("", "323456789012345678"):
            for fallback in (False, True):
                with self.subTest(channel=channel, fallback=fallback):
                    result = resolve_reason(
                        self.reason("mmr_unverified"),
                        self.event(
                            refusal_fix_channel_id=channel,
                            refusal_fix_host_fallback=fallback,
                        ),
                    )
                    kinds = [f.kind for f in result.fixes]
                    self.assertEqual(
                        FixKind.CONTACT_HOST in kinds, not channel or fallback
                    )
                    self.assertEqual(FixKind.OPEN_TICKET in kinds, bool(channel))

    def test_no_host_owner_guild_or_discord_id(self) -> None:
        event = self.event(
            refusal_fix_channel_id="", host=SimpleNamespace(pk=4, discordId=None)
        )
        self.assertEqual(
            resolve_fix(self.reason("unknown"), event).url,
            "https://events.example.test/user/4",
        )
        event.host = None
        self.assertEqual(resolve_fix(self.reason("unknown"), event).user_id, 5)
        event.organization = None
        action = resolve_fix(self.reason("unknown"), event)
        self.assertEqual(
            (action.label, action.url, action.user_id),
            ("Contact the event organizers", None, None),
        )
        event.refusal_fix_channel_id = "323456789012345678"
        self.assertIsNone(resolve_fix(self.reason("unknown"), event).url)

    def test_wait_requires_upcoming_known_future_time(self) -> None:
        future = timezone.now() + timedelta(days=2)
        for state, timestamp, expected in (
            ("upcoming", future, FixKind.WAIT_UNTIL),
            ("in_progress", future, FixKind.OPEN_TICKET),
            ("upcoming", timezone.now() - timedelta(days=1), FixKind.OPEN_TICKET),
            ("upcoming", None, FixKind.OPEN_TICKET),
            ("upcoming", "invalid", FixKind.OPEN_TICKET),
        ):
            with self.subTest(state=state, timestamp=timestamp):
                action = resolve_fix(
                    self.reason("event_not_accepting_signups", available_at=timestamp),
                    self.event(state=state),
                )
                self.assertEqual(action.kind, expected)

    def test_urls_are_trusted(self) -> None:
        event = self.event(
            refusal_fix_channel_id="<@123>",
            host=SimpleNamespace(pk=4, discordId="evil"),
        )
        action = resolve_fix(self.reason("unknown", url="https://evil.test"), event)
        self.assertIsNone(action.discord_user_id)
        self.assertEqual(action.url, "https://events.example.test/user/4")
        event.refusal_fix_channel_id = "323456789012345678"
        event.organization.discord_server_id = "bad/server"
        self.assertIsNone(resolve_fix(self.reason("unknown"), event).url)

    def test_resolver_returns_new_values(self) -> None:
        reason = self.reason("profile_incomplete", historical="fact")
        original = EligibilityResult((reason,))
        result = resolve_result(original, self.event())
        self.assertIsNot(result, original)
        self.assertIsNot(result.reasons[0], reason)
        self.assertEqual(reason.fixes, ())
        resolved = result.reasons[0]
        self.assertEqual(
            (resolved.message, resolved.rule, resolved.params, resolved.severity),
            (reason.message, reason.rule, reason.params, reason.severity),
        )
        self.assertEqual(resolved.fix, resolved.fixes[0])
