"""Opt-in audience fixtures for the org-features sequential E2E project."""

from datetime import timedelta
from typing import Any, Final

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from common.game import GameType
from events.constants import SignupStatus
from events.models import Event, EventSignup
from org.models import Organization, OrgUser, OrgUserGameMmr, PromoSend
from tests.data.org_features import OF_PROMOTER, ORG_FEATURES_DISCORD_BASE
from user.models import PositionsModel

GUILD_ID: Final[str] = "730000000000009901"
NEVER_ACTIVE_PK: Final[int] = 7390
OUTSIDER_PK: Final[int] = 7391
NEVER_ACTIVE_MMR: Final[int] = 3800
_original_discord_settings: tuple[str | None, str] | None = None


def restore_promotion_audience_settings() -> None:
    global _original_discord_settings
    if _original_discord_settings is not None:
        settings.DISCORD_BOT_TOKEN, settings.DISCORD_API_BASE_URL = (
            _original_discord_settings
        )
        _original_discord_settings = None
    cache.delete(f"discord_members_{GUILD_ID}")
    CustomUser.objects.filter(
        discordId__in=[str(ORG_FEATURES_DISCORD_BASE + pk) for pk in range(7380, 7392)]
    ).delete()
    CustomUser.objects.filter(pk__in=(NEVER_ACTIVE_PK, OUTSIDER_PK)).delete()


# key, age in days, linked account, bot
MEMBERS: Final[tuple[tuple[str, int, bool, bool], ...]] = (
    ("fresh", 2, True, False),
    ("week", 10, True, False),
    ("month", 20, True, False),
    ("quarter", 60, True, False),
    ("old", 100, True, False),
    ("signed", 3, True, False),
    ("messaged", 4, True, False),
    ("declined", 5, True, False),
    ("unlinked", 1, False, False),
    ("bot", 1, False, True),
)

# Org MMR per game; "week" has only a Deadlock rating so the Dota 2 event shows Unknown.
MEMBER_MMRS: Final[dict[str, dict[int, int]]] = {
    "fresh": {GameType.DOTA2: 4500},
    "week": {GameType.DEADLOCK: 5200},
    "month": {GameType.DOTA2: 3000},
    "quarter": {GameType.DOTA2: 6200},
    "signed": {GameType.DOTA2: 3500},
    "messaged": {GameType.DOTA2: 2500},
}


def seed_promotion_audiences(org: Organization, event: Event) -> dict[str, Any]:
    global _original_discord_settings
    if _original_discord_settings is None:
        _original_discord_settings = (
            settings.DISCORD_BOT_TOKEN,
            settings.DISCORD_API_BASE_URL,
        )
    settings.DISCORD_BOT_TOKEN = "audience-e2e-cache-only"
    settings.DISCORD_API_BASE_URL = "http://127.0.0.1:9"
    now = timezone.now()
    org.discord_server_id = GUILD_ID
    org.save(update_fields=["discord_server_id"])
    members: list[dict[str, Any]] = []
    refs: dict[str, Any] = {}
    activity = Event.objects.create(
        organization=org,
        name="Audience activity history",
        scheduled_at=now - timedelta(days=110),
    )
    for index, (key, age, linked, bot) in enumerate(MEMBERS):
        pk = 7380 + index
        discord_id = str(ORG_FEATURES_DISCORD_BASE + pk)
        if not linked:
            CustomUser.objects.filter(discordId=discord_id).delete()
        user: CustomUser | None = None
        if linked:
            user = CustomUser.objects.filter(pk=pk).first()
            if user is None:
                user = CustomUser(pk=pk, positions=PositionsModel.objects.create())
                user.set_unusable_password()
            user.username = f"audience_{key}"
            user.discordId = discord_id
            user.discordUsername = f"handle_{key}"
            user.discordNickname = f"Global {key}"
            user.save()
            org_user, _ = OrgUser.objects.update_or_create(
                organization=org,
                user=user,
                defaults={"guild_nickname": f"Guild {key}"},
            )
            OrgUserGameMmr.objects.filter(org_user=org_user).delete()
            for game, mmr in MEMBER_MMRS.get(key, {}).items():
                OrgUserGameMmr.objects.create(
                    org_user=org_user, game_type=game, mmr=mmr
                )
            signup = EventSignup.objects.create(
                event=activity,
                user=user,
                status=SignupStatus.APPROVED,
            )
            EventSignup.objects.filter(pk=signup.pk).update(
                signed_up_at=now - timedelta(days=age),
            )
        members.append(
            {
                "user": {
                    "id": discord_id,
                    "username": f"handle_{key}",
                    "global_name": f"Global {key}",
                    "bot": bot,
                    "avatar": None,
                },
                "nick": f"Guild {key}",
                "joined_at": (now - timedelta(days=age)).isoformat(),
            }
        )
        refs[key] = {
            "pk": user.pk if user else None,
            "discord_id": discord_id,
            "mmr": MEMBER_MMRS.get(key, {}).get(GameType.DOTA2),
        }
        if key in ("signed", "declined"):
            EventSignup.objects.create(
                event=event,
                user=user,
                status=SignupStatus.APPROVED
                if key == "signed"
                else SignupStatus.CANCELLED,
            )
        if key == "messaged":
            PromoSend.objects.create(
                organization=org,
                event=event,
                recipient=user,
                sender_id=OF_PROMOTER.pk,
                text="Seeded audience invite",
                earns_points=False,
            )
    sender = CustomUser.objects.get(pk=OF_PROMOTER.pk)
    signup = EventSignup.objects.create(event=activity, user=sender)
    EventSignup.objects.filter(pk=signup.pk).update(signed_up_at=now)
    members.append(
        {
            "user": {"id": sender.discordId, "username": sender.username, "bot": False},
            "joined_at": now.isoformat(),
        }
    )
    cache.set(f"discord_members_{GUILD_ID}", members, timeout=3600)
    refs.update(_seed_membership_only(org))
    invalidate_obj(org)
    return refs


def _linked_user(pk: int, username: str, handle: str, nickname: str) -> CustomUser:
    discord_id = str(ORG_FEATURES_DISCORD_BASE + pk)
    CustomUser.objects.filter(pk=pk).delete()
    CustomUser.objects.filter(discordId=discord_id).delete()
    user = CustomUser(
        pk=pk,
        username=username,
        discordId=discord_id,
        discordUsername=handle,
        discordNickname=nickname,
        positions=PositionsModel.objects.create(),
    )
    user.set_unusable_password()
    user.save()
    return user


def _seed_membership_only(org: Organization) -> dict[str, dict[str, Any]]:
    """A selected-org member with no activity and a same-named non-member,
    both absent from the guild cache."""
    never_active = _linked_user(
        NEVER_ACTIVE_PK,
        "audience_never_active",
        "handle_never_active",
        "Global never_active",
    )
    org_user = OrgUser.objects.create(
        organization=org, user=never_active, guild_nickname="Guild never_active"
    )
    OrgUserGameMmr.objects.create(
        org_user=org_user, game_type=GameType.DOTA2, mmr=NEVER_ACTIVE_MMR
    )
    outsider = _linked_user(
        OUTSIDER_PK,
        "outsider_never_active",
        "handle_outsider_never_active",
        "Global never_active",
    )
    return {
        "never_active": {
            "pk": never_active.pk,
            "discord_id": never_active.discordId,
            "mmr": NEVER_ACTIVE_MMR,
        },
        "outsider": {
            "pk": outsider.pk,
            "discord_id": outsider.discordId,
            "mmr": None,
        },
    }
