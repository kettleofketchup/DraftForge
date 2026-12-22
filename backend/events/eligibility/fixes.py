"""Refresh remediation routes without changing historical evaluation facts."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from discordbot.models import DiscordEventMsgSignup, DiscordMessageLog
from events.eligibility_contract.reasons import (
    EligibilityResult,
    FixAction,
    FixKind,
    Reason,
    ReasonCode,
)

if TYPE_CHECKING:
    from events.models import Event


def _snowflake(value: object) -> str | None:
    text = str(value) if value is not None else ""
    return text if re.fullmatch(r"[0-9]{17,20}", text) else None


def _site_url(path: str) -> str:
    return f"{settings.SITE_URL.rstrip('/')}{path}"


def _host(event: Event) -> FixAction:
    org = event.organization
    host = event.host or (org.owner if org else None)
    if host is None:
        return FixAction(FixKind.CONTACT_HOST, label="Contact the event organizers")
    return FixAction(
        FixKind.CONTACT_HOST,
        url=_site_url(f"/user/{host.pk}"),
        label="Ask an event host",
        user_id=host.pk,
        discord_user_id=_snowflake(host.discordId),
    )


def _contact(event: Event) -> tuple[FixAction, ...]:
    channel = _snowflake(event.refusal_fix_channel_id)
    if channel is None:
        return (_host(event),)
    guild = (
        _snowflake(event.organization.discord_server_id) if event.organization else None
    )
    ticket = FixAction(
        FixKind.OPEN_TICKET,
        url=f"https://discord.com/channels/{guild}/{channel}" if guild else None,
        label=event.refusal_fix_label,
        channel_id=channel,
    )
    return (ticket, _host(event)) if event.refusal_fix_host_fallback else (ticket,)


_DISCORD_INVITE = re.compile(
    r"https://(discord\.gg|discord\.com/invite)/[A-Za-z0-9-]{2,32}/?"
)


def _join(event: Event) -> FixAction | None:
    """Discord-server membership joins by the org's invite link when it is one;
    otherwise link the org page. A missing role has no self-serve fix."""
    org = event.organization
    mode = event.membership_requirement
    if org is None or mode == "discord_role":
        return None
    if mode == "discord_guild" and _DISCORD_INVITE.fullmatch(org.discord_link or ""):
        return FixAction(FixKind.JOIN_ORG, org.discord_link, label=f"Join {org.name}")
    return FixAction(
        FixKind.JOIN_ORG,
        _site_url(f"/organizations/{org.pk}"),
        label=f"View {org.name}",
    )


def signup_post_location(event: Event) -> tuple[str, str] | None:
    """(channel or thread, message) of the event's posted signup message."""
    post = (
        DiscordEventMsgSignup.objects.filter(
            event_id=event.pk, has_posted=True, message_id__isnull=False
        )
        .values_list("thread_id", "channel_id", "message_id")
        .first()
    )
    if post is not None:
        thread, channel, message = post
        where, msg = _snowflake(thread) or _snowflake(channel), _snowflake(message)
        if where and msg:
            return where, msg
    announced = (
        DiscordMessageLog.objects.filter(
            source="event_announcement", source_id=event.pk, success=True
        )
        .values_list("channel_id", "discord_message_id")
        .first()
    )
    if announced is not None:
        channel, message = _snowflake(announced[0]), _snowflake(announced[1])
        if channel and message:
            return channel, message
    return None


def _discord_signup(event: Event) -> FixAction:
    guild = (
        _snowflake(event.organization.discord_server_id) if event.organization else None
    )
    url = None
    if guild:
        post = signup_post_location(event)
        url = (
            f"https://discord.com/channels/{guild}/{post[0]}/{post[1]}"
            if post
            else f"https://discord.com/channels/{guild}"
        )
    return FixAction(FixKind.SIGN_UP_IN_DISCORD, url, label="Sign up from Discord")


def _opening(reason: Reason, event: Event) -> datetime | None:
    value = reason.params.get("available_at") or getattr(event, "signups_open_at", None)
    if isinstance(value, str):
        try:
            value = parse_datetime(value)
        except ValueError:
            return None
    own_window = reason.code == ReasonCode.SIGNUP_WINDOW_NOT_OPEN
    if not (own_window or event.state == "upcoming") or not isinstance(value, datetime):
        return None
    if timezone.is_naive(value) or value <= timezone.now():
        return None
    return value


def resolve_reason(reason: Reason, event: Event) -> Reason:
    contact = _contact(event)
    primary: FixAction | None = None
    if reason.code == ReasonCode.STEAM_ID_MISSING:
        primary = FixAction(
            FixKind.LINK_STEAM, _site_url("/edit-profile"), label="Add your Steam ID"
        )
    elif reason.code == ReasonCode.STEAM_ACCOUNT_NOT_FOUND:
        primary = FixAction(
            FixKind.LINK_STEAM, _site_url("/edit-profile"), label="Fix your Friend ID"
        )
    elif reason.code in (ReasonCode.PROOF_MISSING, ReasonCode.PROOF_STALE):
        primary = FixAction(
            FixKind.SUBMIT_PROOF, _site_url("/profile"), label="Submit proof"
        )
    elif reason.code == ReasonCode.PROFILE_INCOMPLETE:
        primary = FixAction(
            FixKind.UPDATE_PROFILE, _site_url("/profile"), label="Update your profile"
        )
    elif reason.code == ReasonCode.ALREADY_SIGNED_UP:
        primary = FixAction(
            FixKind.VIEW_EVENT,
            _site_url(f"/events/{event.pk}"),
            label="Manage your RSVP",
        )
    elif (
        reason.code == ReasonCode.RSVP_RESTRICTED
        and reason.params.get("policy") == "maybe_only"
    ):
        primary = FixAction(FixKind.SIGN_UP_MAYBE, label="Sign up as Maybe")
    elif reason.code == ReasonCode.NOT_A_MEMBER:
        primary = _join(event)
    elif reason.code == ReasonCode.ACCOUNT_UNKNOWN:
        login = FixAction(
            FixKind.LOG_IN,
            _site_url(f"/events/{event.pk}"),
            label="Log in with Discord",
        )
        join = _join(event)
        contact = (join, *contact) if join else contact
        primary = login
    elif reason.code == ReasonCode.MEMBERSHIP_UNVERIFIED:
        primary = _discord_signup(event)
    elif reason.code in (
        ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS,
        ReasonCode.SIGNUP_WINDOW_NOT_OPEN,
    ):
        available = _opening(reason, event)
        if available:
            primary = FixAction(
                FixKind.WAIT_UNTIL,
                label="Wait until signups open",
                available_at=available,
            )
    actions = (primary, *contact) if primary else contact
    return replace(reason, fix=actions[0], fixes=actions)


def resolve_fix(reason: Reason, event: Event) -> FixAction | None:
    return resolve_reason(reason, event).fix


def resolve_result(result: EligibilityResult, event: Event) -> EligibilityResult:
    return EligibilityResult(
        tuple(resolve_reason(reason, event) for reason in result.reasons)
    )
