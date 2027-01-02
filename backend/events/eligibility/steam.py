"""The player's Steam Friend ID, stored once on ``CustomUser.steam_account_id``."""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_after_commit
from events.eligibility_contract.reasons import Reason, ReasonCode, Rule, Severity
from events.eligibility_contract.requirements import steam_id_rule
from events.models import Event
from org.permissions import has_org_staff_access
from steam.services.account_lookup import (
    SteamLookupRateLimited,
    ensure_steam_account_exists,
    lookup_enabled_for,
    steam_account_exists,
    steam_account_unreachable,
)
from telemetry.logging import get_logger
from user.steam_accounts import (
    log_steam_verification_change,
    mark_steam_account_verified,
    steam_account_id_holder,
)
from user.steam_verification.permissions import VerifyGrant, can_verify_steam_account

log = get_logger(__name__)

# Steam account IDs are unsigned 32-bit; 0 is never assigned.
STEAM_ACCOUNT_ID_RANGE: Final[range] = range(1, 2**32)
FRIEND_ID_MAX_LENGTH: Final[int] = 20

UNCONFIRMED_NOTICE: Final[str] = (
    "Steam couldn't be reached to confirm your Friend ID {id}. "
    "You're signed up; organizers will see it as unconfirmed."
)

_OUTCOME_FIELDS: Final[tuple[str, ...]] = (
    "steam_account_exists_checked_at",
    "steam_account_not_found_at",
    "steam_account_lookup_failed_at",
)


class FriendIdCheck(StrEnum):
    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"
    SKIPPED = "skipped"
    NEEDS_LOOKUP = "needs_lookup"


def _duplicate_error(account_id: int) -> ValidationError:
    return ValidationError(
        f"Friend ID {account_id} is already registered to another account. "
        f"Contact an admin or login to {settings.SITE_URL} to claim it. "
        "If this is your account, contact an organizer.",
        code="duplicate_friend_id",
    )


def _not_found_error(account_id: int) -> ValidationError:
    return ValidationError(
        f"No Steam account has Friend ID {account_id}. Check the number on your "
        "Dota 2 profile or Steam friends page.",
        code="steam_account_not_found",
        params={"account_id": account_id},
    )


def _stored_not_found_error(account_id: int) -> ValidationError:
    return ValidationError(
        f"Steam has no account with Friend ID {account_id}. Check the number on "
        "your Dota 2 profile or Steam friends page and enter it again. Entering "
        "the same number checks it again.",
        code="steam_account_not_found",
        params={"account_id": account_id},
    )


def _unreachable_recheck_error(account_id: int) -> ValidationError:
    return ValidationError(
        f"Steam couldn't be reached to re-check Friend ID {account_id}. Try again "
        "in a few minutes or enter a different number.",
        code="steam_unreachable_recheck",
    )


def _rate_limited_error() -> ValidationError:
    return ValidationError(
        "Too many Friend ID checks. Try again in an hour.",
        code="steam_lookup_rate_limited",
    )


def _verified_elsewhere_error(user: CustomUser) -> ValidationError:
    verifier = user.steam_account_verified_org_name or "site staff"
    return ValidationError(
        f"Friend ID {user.steam_account_id} was verified by {verifier}. Only "
        f"{verifier} or site staff can change or clear it.",
        code="steam_account_verified_elsewhere",
    )


def friend_id_not_found_reason(account_id: int, message: str) -> Reason:
    """The signup refusal for a Friend ID Steam has no account for."""
    return Reason(
        ReasonCode.STEAM_ACCOUNT_NOT_FOUND,
        Severity.BLOCK,
        Rule.STEAM_ACCOUNT_EXISTS,
        message,
        params={"account_id": account_id},
    )


def stored_not_found_reason(account_id: int) -> Reason:
    """The refusal for a stored Friend ID Steam reported as not found."""
    return friend_id_not_found_reason(
        account_id, _stored_not_found_error(account_id).messages[0]
    )


def friend_id_error_status(code: str | None) -> int:
    return {
        "steam_lookup_rate_limited": 429,
        "steam_account_verified_elsewhere": 403,
        "steam_unreachable_recheck": 503,
    }.get(code or "", 400)


def _may_replace_verified_id(user: CustomUser, actor: CustomUser | None) -> bool:
    if not user.steam_account_verified:
        return True
    if actor is None or not actor.is_authenticated or actor.pk == user.pk:
        return False
    if actor.is_staff or actor.is_superuser:
        return True
    org_id = user.steam_account_verified_org_id
    if org_id is None:
        return False
    if has_org_staff_access(actor, user.steam_account_verified_org):
        return True
    grant = can_verify_steam_account(actor, user)
    return grant is not None and grant.org_id == org_id


def _normalise_friend_id(fid: str | None) -> int | None:
    """The integer Friend ID in ``fid``, or None when blank."""
    fid = (fid or "").strip()
    if not fid:
        return None
    if not (fid.isascii() and fid.isdigit()) or len(fid) > FRIEND_ID_MAX_LENGTH:
        raise ValidationError(
            f"Friend ID must be digits only (max {FRIEND_ID_MAX_LENGTH}).",
            code="invalid_friend_id",
        )
    account_id = int(fid)
    if account_id not in STEAM_ACCOUNT_ID_RANGE:
        raise ValidationError(
            f"Friend ID must be between 1 and {STEAM_ACCOUNT_ID_RANGE.stop - 1}.",
            code="invalid_friend_id",
        )
    return account_id


def _local_checks(
    fid: str | None, user: CustomUser, *, allow_change: bool
) -> int | None:
    account_id = _normalise_friend_id(fid)
    if account_id is None or user.steam_account_id == account_id:
        return None
    if user.steam_account_id is not None and not allow_change:
        if user.steam_account_verified:
            verifier = user.steam_account_verified_org_name or "site staff"
            message = (
                f"Your Friend ID {user.steam_account_id} was verified by "
                f"{verifier}; contact them to change it."
            )
        else:
            message = (
                f"Your Friend ID is already set to {user.steam_account_id}; "
                "change it from your profile."
            )
        raise ValidationError(message, code="friend_id_already_set")
    if steam_account_id_holder(account_id, exclude_pk=user.pk) is not None:
        raise _duplicate_error(account_id)
    return account_id


def precheck_friend_id(
    fid: str | None,
    user: CustomUser,
    *,
    allow_change: bool = False,
    budget_user: CustomUser | None = None,
) -> int | None:
    """Local checks, then the Steam lookup. Call outside any atomic block.

    Returns the Friend ID to store, or None when nothing changes.
    """
    account_id = _local_checks(fid, user, allow_change=allow_change)
    if account_id is None:
        return None
    try:
        exists = ensure_steam_account_exists(
            account_id, budget_user=budget_user or user
        )
    except SteamLookupRateLimited as exc:
        raise _rate_limited_error() from exc
    if exists is False:
        raise _not_found_error(account_id)
    return account_id


def event_requires_friend_id(event: Event) -> bool:
    return steam_id_rule(event) is not None or bool(event.require_profile_complete)


def friend_id_check_needed(fid: str | None, user: CustomUser, event: Event) -> bool:
    """Whether check_signup_friend_id has anything to do; no DB or cache reads."""
    if fid is not None and fid.strip():
        return True
    return (
        event_requires_friend_id(event)
        and user.steam_account_id is not None
        and not user.steam_account_confirmed
    )


def friend_id_replaceable(user: CustomUser) -> bool:
    return user.steam_account_not_found


def unconfirmed_notice(user: CustomUser) -> str:
    return UNCONFIRMED_NOTICE.format(id=user.steam_account_id)


def record_friend_id_lookup(user: CustomUser, exists: bool | None) -> None:
    """Store Steam's answer for the user's current Friend ID.

    Writes nothing when the ID changed since the lookup. A not-found flag is
    only cleared by a definite answer. Call outside atomic or inside one.
    """
    account_id = user.steam_account_id
    if account_id is None:
        return
    user.refresh_from_db(
        fields=[
            "steam_account_id",
            "steamid",
            "steam_account_verified_at",
            *_OUTCOME_FIELDS,
        ],
        from_queryset=CustomUser.objects.nocache(),
    )
    if user.steam_account_id != account_id:
        log.info(
            "steam_friend_id_lookup_record_skipped",
            system="events",
            subsystem="services",
            user_id=user.pk,
            reason="friend_id_changed",
        )
        return
    now = timezone.now()
    if exists is True:
        outcome = "exists"
        values: dict[str, object] = {
            "steam_account_exists_checked_at": now,
            "steam_account_not_found_at": None,
            "steam_account_lookup_failed_at": None,
        }
    elif exists is False:
        outcome = "not_found"
        values = {
            "steam_account_exists_checked_at": None,
            "steam_account_not_found_at": now,
            "steam_account_lookup_failed_at": None,
        }
    elif user.steam_account_not_found_at is None:
        outcome = "lookup_failed"
        values = {"steam_account_lookup_failed_at": now}
    else:
        outcome = "lookup_failed_flag_kept"
        values = {}
    for name, value in values.items():
        setattr(user, name, value)
    if values:
        user.save(update_fields=list(values))
        invalidate_after_commit(user)
    log.info(
        "steam_friend_id_lookup_recorded",
        system="events",
        subsystem="services",
        user_id=user.pk,
        outcome=outcome,
    )


def stamp_new_friend_id_lookup(user: CustomUser, account_id: int) -> str | None:
    """Stamp the cached Steam answer for a new ``account_id`` on ``user``, unsaved.

    Returns the field set, or None when there is no cached answer.
    """
    if steam_account_exists(account_id, cache_only=True) is True:
        field = "steam_account_exists_checked_at"
    elif steam_account_unreachable(account_id):
        field = "steam_account_lookup_failed_at"
    else:
        return None
    setattr(user, field, timezone.now())
    return field


def _resolve_stored(
    user: CustomUser, account_id: int, exists: bool | None, *, flagged: bool
) -> FriendIdCheck:
    if exists is True:
        record_friend_id_lookup(user, True)
        return FriendIdCheck.CONFIRMED
    if exists is False:
        record_friend_id_lookup(user, False)
        raise _stored_not_found_error(account_id)
    if flagged:
        raise _unreachable_recheck_error(account_id)
    record_friend_id_lookup(user, None)
    return FriendIdCheck.UNCONFIRMED


def recheck_stored_friend_id(
    user: CustomUser, *, explicit: bool, network: bool = True
) -> FriendIdCheck:
    """Check the user's stored, not yet confirmed Friend ID with Steam.

    ``explicit`` is a member re-entering the same ID: a fresh, budgeted lookup
    that raises on the rate limit, and a flagged ID Steam can't re-check is
    refused. An implicit recheck is uncharged and never refuses on an outage.
    Every UNCONFIRMED is recorded as a failed lookup. Call outside atomic.
    """
    account_id = user.steam_account_id
    if account_id is None:
        return FriendIdCheck.SKIPPED
    if user.steam_account_confirmed:
        return FriendIdCheck.CONFIRMED
    flagged = user.steam_account_not_found
    if flagged and not explicit:
        raise _stored_not_found_error(account_id)
    if not lookup_enabled_for(account_id):
        return FriendIdCheck.SKIPPED
    if not network:
        cached = None if explicit else steam_account_exists(account_id, cache_only=True)
        if cached is None and not steam_account_unreachable(account_id):
            return FriendIdCheck.NEEDS_LOOKUP
        return _resolve_stored(user, account_id, cached, flagged=flagged)
    try:
        exists = ensure_steam_account_exists(
            account_id, budget_user=user, fresh=explicit, charge_budget=explicit
        )
    except SteamLookupRateLimited as exc:
        raise _rate_limited_error() from exc
    return _resolve_stored(user, account_id, exists, flagged=flagged)


def _check_new_friend_id(
    account_id: int, user: CustomUser, event: Event, *, network: bool
) -> FriendIdCheck:
    allow_change = friend_id_replaceable(user)
    if network:
        precheck_friend_id(str(account_id), user, allow_change=allow_change)
    else:
        validate_friend_id(str(account_id), user, allow_change=allow_change)
    if not event_requires_friend_id(event) or not lookup_enabled_for(account_id):
        return FriendIdCheck.SKIPPED
    if steam_account_exists(account_id, cache_only=True) is True:
        return FriendIdCheck.CONFIRMED
    if steam_account_unreachable(account_id):
        return FriendIdCheck.UNCONFIRMED
    return FriendIdCheck.SKIPPED if network else FriendIdCheck.NEEDS_LOOKUP


def check_signup_friend_id(
    fid: str | None, user: CustomUser, event: Event, *, network: bool = True
) -> FriendIdCheck:
    """The Friend ID check for a self-serve signup. Call outside atomic.

    Raises ValidationError (steam_account_not_found, steam_lookup_rate_limited,
    steam_unreachable_recheck, friend_id_already_set, duplicate_friend_id,
    invalid_friend_id). ``network=False`` never calls Steam and returns
    NEEDS_LOOKUP when an answer is missing.
    """
    typed = _normalise_friend_id(fid)
    stored = user.steam_account_id
    if typed is not None and typed != stored:
        return _check_new_friend_id(typed, user, event, network=network)
    if stored is None:
        return FriendIdCheck.SKIPPED
    required = event_requires_friend_id(event)
    if typed is not None and not user.steam_account_confirmed:
        try:
            result = recheck_stored_friend_id(user, explicit=True, network=network)
        except ValidationError:
            if required:
                raise
            return FriendIdCheck.SKIPPED
        return result if required else FriendIdCheck.SKIPPED
    if not required:
        return FriendIdCheck.SKIPPED
    if user.steam_account_confirmed:
        return FriendIdCheck.CONFIRMED
    return recheck_stored_friend_id(user, explicit=False, network=network)


def refuse_verified_friend_id_change(
    user: CustomUser, new_id: int | None, *, actor: CustomUser | None
) -> None:
    """Raise steam_account_verified_elsewhere when ``actor`` may not change a verified ID."""
    if new_id != user.steam_account_id and not _may_replace_verified_id(user, actor):
        raise _verified_elsewhere_error(user)


def admin_precheck_steam_account_id(
    user: CustomUser, new_id: int | None, *, actor: CustomUser | None
) -> None:
    """Steam lookup for an untrusted staff write, charged to the actor.

    Call outside any atomic block. Trusted writes and unchanged IDs skip it.
    Changing or clearing an ID that another org or site staff verified needs
    that org's staff or site staff.
    """
    if new_id == user.steam_account_id:
        return
    refuse_verified_friend_id_change(user, new_id, actor=actor)
    if new_id is None:
        return
    if can_verify_steam_account(actor, user) is not None:
        return
    precheck_friend_id(str(new_id), user, allow_change=True, budget_user=actor or user)


def apply_admin_steam_account_id(
    user: CustomUser, new_id: int | None, *, actor: CustomUser | None
) -> VerifyGrant | None:
    """Assign a staff-entered Friend ID; a trusted actor verifies a changed one.

    The caller saves, then logs the returned grant with
    ``log_steam_verification_change``.
    """
    changed = user.steam_account_id != new_id
    user.steam_account_id = new_id
    # `None in range` falls back to a linear scan of all 2**32 values.
    if (
        not changed
        or new_id is None
        or new_id not in STEAM_ACCOUNT_ID_RANGE
        or actor is None
    ):
        return None
    grant = can_verify_steam_account(actor, user)
    if grant is not None:
        mark_steam_account_verified(user, actor, org_id=grant.org_id, save=False)
    return grant


def validate_friend_id(
    fid: str | None,
    user: CustomUser,
    *,
    allow_change: bool = False,
    check_exists: bool = True,
) -> int | None:
    """The Friend ID to store on ``user``, or None when nothing changes.

    Blank input and the user's current ID are no-ops. Raises ValidationError
    for a malformed ID, a different ID than the one already set (unless
    ``allow_change``), an ID another user holds, or, with ``check_exists``,
    an ID the cached Steam lookup says has no account. Safe inside atomic.
    """
    account_id = _local_checks(fid, user, allow_change=allow_change)
    if account_id is None:
        return None
    if check_exists and steam_account_exists(account_id, cache_only=True) is False:
        raise _not_found_error(account_id)
    return account_id


def claim_friend_id(
    user: CustomUser,
    fid: str | None,
    *,
    event: Event | None = None,
    verified_by: CustomUser | None = None,
    allow_change: bool = False,
) -> int | None:
    """Validate ``fid`` and store it on an empty ``user.steam_account_id``.

    With ``allow_change`` it also replaces an ID Steam reported as not found.
    The stored ID is stamped as checked from a cached Steam answer, or as a
    failed lookup when Steam was just unreachable. A ``verified_by`` actor
    allowed to vouch for ``user`` verifies the ID in the same save. Returns
    the stored ID, or None when nothing was written.
    """
    account_id = validate_friend_id(
        fid,
        user,
        allow_change=allow_change and friend_id_replaceable(user),
        check_exists=False,
    )
    if account_id is None:
        return None
    grant = can_verify_steam_account(verified_by, user)
    if grant is None and steam_account_exists(account_id, cache_only=True) is False:
        raise _not_found_error(account_id)
    update_fields = ["steam_account_id", "steamid"]
    try:
        with transaction.atomic():
            user.steam_account_id = account_id
            stamped = stamp_new_friend_id_lookup(user, account_id)
            if stamped is not None:
                update_fields.append(stamped)
            if grant is not None:
                mark_steam_account_verified(
                    user, verified_by, org_id=grant.org_id, save=False
                )
            user.save(update_fields=update_fields)
    except IntegrityError as exc:
        user.refresh_from_db(
            fields=[
                "steam_account_id",
                "steamid",
                *CustomUser.STEAM_VERIFICATION_FIELDS,
            ]
        )
        raise _duplicate_error(account_id) from exc
    if grant is not None:
        log_steam_verification_change(user, verified_by, grant.org_id, True)
    invalidate_after_commit(user)
    if event is not None and event.tournament_id is not None:
        invalidate_after_commit(event.tournament)
    log.info(
        "steam_friend_id_set",
        system="events",
        subsystem="services",
        tags=["events", "signup"],
        tags_csv="events,signup",
        user_id=user.pk,
        event_id=event.pk if event is not None else None,
        verified=user.steam_account_verified,
    )
    return account_id
