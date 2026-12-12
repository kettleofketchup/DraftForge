from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from typing import Any

from django.core.cache import cache
from django.db import IntegrityError, connections
from django.test import TestCase, TransactionTestCase
from pydantic import ValidationError
from social_django.models import UserSocialAuth

from app.models import CustomUser
from discordbot.membership_schemas import DiscordMemberPayload
from org.member_resolution import resolve_member_user
from org.models import Organization
from user.discord_identity import resolve_discord_member
from user.models import PositionsModel
from user.pipelines import associate_by_discord_id, save_discord

DISCORD_ID = "555000111222333444"


def payload(**changes: Any) -> DiscordMemberPayload:
    return DiscordMemberPayload(
        **{"discord_id": DISCORD_ID, "username": "member", "bot": False, **changes}
    )


class DiscordIdentityTests(TestCase):
    def test_resolves_existing_by_discord_id(self) -> None:
        existing = CustomUser.objects.create(username="original", discordId=DISCORD_ID)
        user, created = resolve_discord_member(payload())
        self.assertEqual(user.pk, existing.pk)
        self.assertFalse(created)
        self.assertEqual(user.username, "original")

    def test_creates_unusable_password_no_social_auth(self) -> None:
        user, created = resolve_discord_member(
            payload(global_name="Global", nick="Local")
        )
        self.assertTrue(created)
        user.refresh_from_db()
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.social_auth.exists())
        self.assertIsNotNone(user.positions_id)
        self.assertEqual(user.discordId, DISCORD_ID)
        self.assertEqual(user.discordUsername, "member")
        self.assertEqual(user.discordNickname, "Global")
        self.assertEqual(user.nickname, "Local")

    def test_username_conflict_uses_fallback_not_adoption(self) -> None:
        manual = CustomUser.objects.create(username="member")
        user, created = resolve_discord_member(payload())
        self.assertTrue(created)
        self.assertNotEqual(user.pk, manual.pk)
        self.assertEqual(user.username, f"discord_{DISCORD_ID}")
        manual.refresh_from_db()
        self.assertIsNone(manual.discordId)

    def test_fallback_conflict_does_not_adopt_or_leak_positions(self) -> None:
        CustomUser.objects.create(username="member")
        CustomUser.objects.create(username=f"discord_{DISCORD_ID}")
        count = PositionsModel.objects.count()
        with self.assertRaises(IntegrityError):
            resolve_discord_member(payload())
        self.assertEqual(PositionsModel.objects.count(), count)
        self.assertFalse(CustomUser.objects.filter(discordId=DISCORD_ID).exists())

    def test_bot_payload_rejected(self) -> None:
        with self.assertRaises(ValueError):
            resolve_discord_member(payload(bot=True))
        self.assertFalse(CustomUser.objects.exists())

    def test_imported_profile_reclaimed_by_oauth(self) -> None:
        imported, _ = resolve_discord_member(payload())
        result = associate_by_discord_id(uid=DISCORD_ID, user=None)
        self.assertEqual(result["user"].pk, imported.pk)
        UserSocialAuth.objects.create(
            user=imported,
            provider="discord",
            uid=DISCORD_ID,
            extra_data={"id": DISCORD_ID, "username": "member", "avatar": None},
        )
        saved = save_discord(strategy=None, details={}, user=result["user"])
        self.assertEqual(saved["user"].pk, imported.pk)
        self.assertEqual(CustomUser.objects.count(), 1)

    def test_payload_schema_rejects_extra_and_bad_snowflake(self) -> None:
        for changes in (
            {"extra": 1},
            {"discord_id": "123"},
            {"discord_id": "x" * 18},
            {"username": ""},
            {"username": "x" * 33},
            {"global_name": "x" * 33},
            {"avatar": "x" * 65},
            {"nick": "x" * 33},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                payload(**changes)

    def test_discord_api_roundtrip(self) -> None:
        member = payload(global_name="Global", avatar="hash", nick="Local")
        api = member.to_discord_api_dict()
        self.assertEqual(api["user"]["id"], DISCORD_ID)
        self.assertEqual(DiscordMemberPayload.from_discord_api(api), member)

    def test_manual_cache_resolution_delegates_safely(self) -> None:
        owner = CustomUser.objects.create(username="owner")
        org = Organization.objects.create(
            name="Identity", owner=owner, discord_server_id="123"
        )
        key = "discord_members_search_123"
        cache.set(key, [payload().to_discord_api_dict()])
        self.addCleanup(cache.delete, key)
        user, member = resolve_member_user({"discord_id": DISCORD_ID}, org)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(member["user"]["id"], DISCORD_ID)

    def test_invalid_cached_member_rejected(self) -> None:
        owner = CustomUser.objects.create(username="owner")
        org = Organization.objects.create(
            name="Identity", owner=owner, discord_server_id="123"
        )
        key = "discord_members_search_123"
        cache.set(key, [{"user": {"id": DISCORD_ID, "username": ""}}])
        self.addCleanup(cache.delete, key)
        response = resolve_member_user({"discord_id": DISCORD_ID}, org)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(CustomUser.objects.filter(discordId=DISCORD_ID).exists())


class DiscordIdentityRaceTests(TransactionTestCase):
    def test_discord_id_race_returns_winner_and_cleans_positions(self) -> None:
        barrier = Barrier(2, timeout=20)
        before = PositionsModel.objects.count()

        def resolve() -> tuple[int, bool]:
            try:
                barrier.wait()
                user, created = resolve_discord_member(payload())
                return user.pk, created
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: resolve(), range(2)))
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual(PositionsModel.objects.count(), before + 1)
