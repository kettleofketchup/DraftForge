"""Refresh remediation routes without changing historical evaluation facts."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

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


def _opening(reason: Reason, event: Event) -> datetime | None:
    value = reason.params.get("available_at") or getattr(event, "signups_open_at", None)
    if isinstance(value, str):
        try:
            value = parse_datetime(value)
        except ValueError:
            return None
    if event.state != "upcoming" or not isinstance(value, datetime):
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
    elif reason.code == ReasonCode.EVENT_NOT_ACCEPTING_SIGNUPS:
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
