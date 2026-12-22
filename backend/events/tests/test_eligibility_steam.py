"""Steam ID requirements: explicit, Steam games and skill-gated events (#505)."""

from __future__ import annotations

from django.conf import settings

from app.models import GameType
from events.constants import SignupStatus
from events.discord.providers.registry import get_signup_handler
from events.eligibility import evaluate_signup, event_requires_friend_id
from events.eligibility_contract.reasons import (
    FixKind,
    ReasonCode,
    Rule,
    Severity,
)
from events.eligibility_contract.requirements import (
    GatedMetric,
    gated_metrics,
    is_skill_gated,
    steam_id_rule,
)
from events.models import EventSignup
from events.schemas import DotaModalConfig
from events.signups import admission
from events.signups.lifecycle import process_rsvp
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase


class SteamRuleTests(EventTestCase):
    def test_rule_table(self) -> None:
        cases: list[tuple[dict[str, object], str | None]] = [
            ({}, None),
            ({"require_steam_id": True}, Rule.REQUIRE_STEAM_ID),
            ({"require_steam_id_for_steam_games": True}, Rule.STEAM_DOTA_DEADLOCK),
            (
                {
                    "require_steam_id_for_steam_games": True,
                    "game_type": GameType.DEADLOCK,
                },
                Rule.STEAM_DOTA_DEADLOCK,
            ),
            ({"require_steam_id_when_skill_gated": True}, None),
            (
                {"require_steam_id_when_skill_gated": True, "min_mmr": 3000},
                Rule.STEAM_SKILL_GATED,
            ),
            (
                {
                    "require_steam_id_when_skill_gated": True,
                    "allow_battlecup_rating": False,
                },
                Rule.STEAM_SKILL_GATED,
            ),
            (
                {
                    "require_steam_id": True,
                    "require_steam_id_for_steam_games": True,
                },
                Rule.REQUIRE_STEAM_ID,
            ),
        ]
        for fields, expected in cases:
            with self.subTest(**{k: str(v) for k, v in fields.items()}):
                event = self.make_event(**fields)
                self.assertEqual(steam_id_rule(event), expected)
                self.assertEqual(event.steam_id_required, expected is not None)
                self.assertEqual(event_requires_friend_id(event), expected is not None)

    def test_gated_metrics(self) -> None:
        cases: list[tuple[dict[str, object], frozenset[GatedMetric]]] = [
            ({}, frozenset()),
            ({"min_mmr": 3000}, frozenset({GatedMetric.MMR})),
            ({"require_mmr_verified": True}, frozenset({GatedMetric.MMR})),
            (
                {"discord_require_rank_screenshot": True},
                frozenset({GatedMetric.RANK_MEDAL}),
            ),
            (
                {"discord_require_battlecup_screenshot": True},
                frozenset({GatedMetric.BATTLE_CUP}),
            ),
            (
                {"allow_previous_rank": False},
                frozenset({GatedMetric.RANK_MEDAL, GatedMetric.BATTLE_CUP}),
            ),
            ({"game_type": GameType.DEADLOCK, "min_mmr": 3000}, frozenset()),
        ]
        for fields, expected in cases:
            with self.subTest(**{k: str(v) for k, v in fields.items()}):
                event = self.make_event(**fields)
                self.assertEqual(gated_metrics(event), expected)
                self.assertEqual(is_skill_gated(event), bool(expected))


class SteamCheckTests(EventTestCase):
    def test_missing_steam_id_names_the_rule_and_fix(self) -> None:
        cases = [
            ({"require_steam_id_for_steam_games": True}, Rule.STEAM_DOTA_DEADLOCK),
            (
                {
                    "require_steam_id_for_steam_games": True,
                    "game_type": GameType.DEADLOCK,
                },
                Rule.STEAM_DOTA_DEADLOCK,
            ),
            (
                {"require_steam_id_when_skill_gated": True, "min_mmr": 2000},
                Rule.STEAM_SKILL_GATED,
            ),
        ]
        for fields, rule in cases:
            with self.subTest(rule=rule, **{k: str(v) for k, v in fields.items()}):
                event = self.make_event(**fields)
                result = evaluate_signup(event, self.make_user())
                reasons = [
                    r for r in result.reasons if r.code == ReasonCode.STEAM_ID_MISSING
                ]
                self.assertEqual(len(reasons), 1, result.codes)
                reason = reasons[0]
                self.assertEqual(reason.rule, rule)
                self.assertEqual(reason.severity, Severity.NEEDS_APPROVAL)
                assert reason.fix is not None
                self.assertEqual(reason.fix.kind, FixKind.LINK_STEAM)

    def test_registered_steam_id_passes(self) -> None:
        event = self.make_event(require_steam_id_for_steam_games=True)
        user = self.make_user(steamid=76561198000050505)
        self.assertNotIn("steam_id_missing", evaluate_signup(event, user).codes)

    def test_toggles_off_do_not_require(self) -> None:
        event = self.make_event(min_mmr=2000)
        self.assertNotIn(
            "steam_id_missing", evaluate_signup(event, self.make_user()).codes
        )

    def test_refuse_mode_is_not_admitted_and_told_to_link(self) -> None:
        event = self.make_event(
            require_steam_id_for_steam_games=True,
            ineligible_signup_handling="refuse",
        )
        user = self.make_user()
        with self.assertRaises(admission.SignupRefused) as caught:
            process_rsvp(event, user, actor=SYSTEM)
        reason = caught.exception.result.reasons[0]
        self.assertEqual(reason.code, ReasonCode.STEAM_ID_MISSING)
        self.assertEqual(reason.fixes[0].kind, FixKind.LINK_STEAM)
        self.assertEqual(
            reason.fixes[0].url, f"{settings.SITE_URL.rstrip('/')}/edit-profile"
        )
        self.assertFalse(EventSignup.objects.filter(event=event, user=user).exists())

    def test_pending_mode_holds_the_signup(self) -> None:
        event = self.make_event(
            require_steam_id_when_skill_gated=True,
            min_mmr=1000,
            auto_approve=True,
        )
        user = self.make_user()
        process_rsvp(event, user, actor=SYSTEM)
        signup = EventSignup.objects.get(event=event, user=user)
        self.assertEqual(signup.status, SignupStatus.PENDING_APPROVAL)
        self.assertIn("steam_id_missing", signup.unmet_requirements)


class EffectiveModalConfigTests(EventTestCase):
    def test_discord_modal_uses_effective_requirement(self) -> None:
        dota = self.make_event(require_steam_id_for_steam_games=True)
        self.assertTrue(DotaModalConfig.from_event(dota).require_steam_id)
        self.assertTrue(
            get_signup_handler(dota.game_type).modal_config(dota).require_steam_id
        )
        deadlock = self.make_event(
            require_steam_id_for_steam_games=True, game_type=GameType.DEADLOCK
        )
        self.assertTrue(
            get_signup_handler(deadlock.game_type)
            .modal_config(deadlock)
            .require_steam_id
        )
        plain = self.make_event()
        self.assertFalse(DotaModalConfig.from_event(plain).require_steam_id)
