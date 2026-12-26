"""Pre-built Discord embed templates."""

from typing import Any

from django.conf import settings


def event_announcement_embed(template: Any) -> dict[str, Any]:
    """Build embed dict from EventTemplate."""
    return {
        "title": template.title,
        "description": template.description,
        "color": int(template.color.lstrip("#"), 16),
        "footer": {"text": "React: \u2705 Sign Up | \u2753 Maybe | \u274c No"},
    }


def tournament_created_embed(tournament: Any) -> dict[str, Any]:
    """Rich embed for tournament announcements."""
    embed: dict[str, Any] = {
        "title": f"\U0001f3c6 New Tournament: {tournament.name}",
        "description": "A new tournament has been created!",
        "color": 0x00FF00,
        "fields": [],
    }

    if hasattr(settings, "SITE_URL"):
        embed["url"] = f"{settings.SITE_URL}/tournament/{tournament.id}"

    return embed


def draft_ready_embed(draft: Any) -> dict[str, Any]:
    """Rich embed when draft is ready to start."""
    embed: dict[str, Any] = {
        "title": f"\U0001f4cb Draft Ready: {draft.name}",
        "description": "The draft is ready to begin!",
        "color": 0x5865F2,
    }

    if hasattr(settings, "SITE_URL"):
        embed["url"] = f"{settings.SITE_URL}/draft/{draft.id}"

    return embed


def results_posted_embed(tournament: Any) -> dict[str, Any]:
    """Rich embed for tournament results."""
    embed: dict[str, Any] = {
        "title": f"\U0001f389 Results Posted: {tournament.name}",
        "description": "Check out the final standings!",
        "color": 0xFFD700,
    }

    if hasattr(settings, "SITE_URL"):
        embed["url"] = f"{settings.SITE_URL}/tournament/{tournament.id}/results"

    return embed
