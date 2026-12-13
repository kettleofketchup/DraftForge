"""Resolve trusted guild members without claiming accounts by handle."""

from django.db import IntegrityError, transaction

from app.models import CustomUser
from discordbot.membership_schemas import DiscordMemberPayload


def resolve_discord_member(payload: DiscordMemberPayload) -> tuple[CustomUser, bool]:
    if payload.bot:
        raise ValueError("Bot accounts cannot become organization members")

    existing = CustomUser.objects.nocache().filter(discordId=payload.discord_id).first()
    if existing is not None:
        return existing, False

    fallback = f"discord_{payload.discord_id}"
    for username in (payload.username, fallback):
        try:
            with transaction.atomic():
                user = CustomUser()
                user.createFromDiscordData(payload.to_discord_api_dict())
                user.username = username
                user.set_unusable_password()
                user.save()
            return user, True
        except IntegrityError:
            winner = (
                CustomUser.objects.nocache()
                .filter(discordId=payload.discord_id)
                .first()
            )
            if winner is not None:
                return winner, False
            if username == fallback:
                raise
    raise AssertionError("unreachable")
