"""Value types returned by the eligibility evaluator."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

from django.db import models


class ReasonCode(models.TextChoices):
    """Stable codes; the values are stored on signups and read by the clients."""

    EVENT_NOT_ACCEPTING_SIGNUPS = (
        "event_not_accepting_signups",
        "Event not accepting signups",
    )
    USER_SIGNUPS_DISABLED = "user_signups_disabled", "Self-service signups disabled"
    SIGNUP_WINDOW_NOT_OPEN = "signup_window_not_open", "Sign-ups not open for you yet"
    SIGNUP_WINDOW_CLOSED = "signup_window_closed", "Sign-ups closed"
    ALREADY_SIGNED_UP = "already_signed_up", "Already signed up"
    SIGNUP_DROPPED = "signup_dropped", "Signup dropped by staff"
    STEAM_ID_MISSING = "steam_id_missing", "Steam friend ID missing"
    STEAM_ACCOUNT_NOT_FOUND = "steam_account_not_found", "Steam friend ID not found"
    MMR_UNVERIFIED = "mmr_unverified", "MMR not verified"
    PROFILE_INCOMPLETE = "profile_incomplete", "Profile incomplete"
    DOTA_RANK_UNDECLARED = "dota_rank_undeclared", "Rank not declared"
    RANK_TYPE_DISALLOWED = "rank_type_disallowed", "Rank type not accepted"
    RANK_SCREENSHOT_MISSING = "rank_screenshot_missing", "Rank screenshot missing"
    BATTLECUP_SCREENSHOT_MISSING = (
        "battlecup_screenshot_missing",
        "Battle Cup screenshot missing",
    )
    BELOW_MIN_MMR = "below_min_mmr", "Below minimum MMR"
    CONDUCT_BELOW_THRESHOLD = (
        "conduct_below_threshold",
        "Attendance record below org threshold",
    )
    RSVP_RESTRICTED = "rsvp_restricted", "RSVP restricted"
    NOT_A_MEMBER = "not_a_member", "Members only"
    ACCOUNT_UNKNOWN = "account_unknown", "No DraftForge account"
    MEMBERSHIP_UNVERIFIED = "membership_unverified", "Membership not verified"
    PROOF_MISSING = "proof_missing", "Proof not validated"
    PROOF_STALE = "proof_stale", "Proof out of date"
    ON_BEHALF_DISABLED = "on_behalf_disabled", "Signing up others is off"
    ACTOR_NOT_MEMBER = "actor_not_member", "Only members can sign up others"


class Severity(models.TextChoices):
    BLOCK = "block", "Block"
    NEEDS_APPROVAL = "needs_approval", "Needs approval"


class FixKind(models.TextChoices):
    UPDATE_PROFILE = "update_profile", "Update profile"
    LINK_STEAM = "link_steam", "Add your Steam ID"
    OPEN_TICKET = "open_ticket", "Ask for help"
    WAIT_UNTIL = "wait_until", "Wait until signups open"
    CONTACT_HOST = "contact_host", "Contact host"
    VIEW_EVENT = "view_event", "Manage your RSVP"
    SIGN_UP_MAYBE = "sign_up_maybe", "Sign up as Maybe"
    JOIN_ORG = "join_org", "Join the organization"
    SIGN_UP_IN_DISCORD = "sign_up_in_discord", "Sign up from Discord"
    LOG_IN = "log_in", "Log in with Discord"
    SUBMIT_PROOF = "submit_proof", "Submit proof"


class Rule:
    """Slugs naming the rule each reason enforces."""

    REQUIRE_STEAM_ID: Final = "require-steam-id"
    STEAM_ACCOUNT_EXISTS: Final = "steam-account-exists"
    REQUIRE_MMR_VERIFIED: Final = "require-mmr-verified"
    REQUIRE_PROFILE_COMPLETE: Final = "require-profile-complete"
    DOTA_RANK_DECLARED: Final = "dota-rank-declared"
    DOTA_RANK_TYPE: Final = "dota-rank-type"
    DOTA_RANK_SCREENSHOT: Final = "dota-rank-screenshot"
    DOTA_BATTLECUP_SCREENSHOT: Final = "dota-battlecup-screenshot"
    DOTA_MIN_MMR: Final = "dota-min-mmr"
    CONDUCT_REQUIRE_APPROVAL: Final = "conduct-require-approval"
    CONDUCT_BLOCK: Final = "conduct-block"
    NORMAL_WINDOW: Final = "normal-window"
    CONTRIBUTOR_WINDOW: Final = "contributor-window"
    STAFF_WINDOW: Final = "staff-window"
    SIGNUP_CLOSES: Final = "signup-closes"
    RSVP_RESTRICTED_MAYBE_ONLY: Final = "rsvp-restricted-maybe-only"
    RSVP_RESTRICTED_BLOCK: Final = "rsvp-restricted-block"
    MEMBERSHIP_ONLY: Final = "membership-only"
    STEAM_DOTA_DEADLOCK: Final = "steam-dota-deadlock"
    STEAM_SKILL_GATED: Final = "steam-skill-gated"
    PROOF_REQUIRED: Final = "proof-required"
    ON_BEHALF: Final = "on-behalf"


@dataclass(frozen=True, slots=True)
class FixAction:
    kind: FixKind | str
    url: str | None = None
    label: str | None = None
    channel_id: str | None = None
    user_id: int | None = None
    discord_user_id: str | None = None
    available_at: datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": str(self.kind),
            "url": self.url,
            "label": self.label,
            "channel_id": self.channel_id,
            "user_id": self.user_id,
            "discord_user_id": self.discord_user_id,
            "available_at": self.available_at.isoformat().replace("+00:00", "Z")
            if self.available_at
            else None,
        }


@dataclass(frozen=True, slots=True)
class Reason:
    code: ReasonCode | str
    severity: Severity
    rule: str
    message: str
    fix: FixAction | None = None
    params: Mapping[str, Any] = field(default_factory=dict)
    fixes: tuple[FixAction, ...] = ()

    def __post_init__(self) -> None:
        actions = tuple(self.fixes) or ((self.fix,) if self.fix else ())
        object.__setattr__(self, "fixes", actions)
        object.__setattr__(self, "fix", actions[0] if actions else None)

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": str(self.code),
            "severity": str(self.severity),
            "rule": self.rule,
            "message": self.message,
            "fix": self.fix.as_dict() if self.fix else None,
            "fixes": [action.as_dict() for action in self.fixes],
            "params": dict(self.params),
        }


@dataclass(frozen=True, slots=True)
class EligibilityResult:
    reasons: tuple[Reason, ...] = ()

    @property
    def blocking(self) -> tuple[Reason, ...]:
        return tuple(r for r in self.reasons if r.severity == Severity.BLOCK)

    @property
    def approval(self) -> tuple[Reason, ...]:
        return tuple(r for r in self.reasons if r.severity == Severity.NEEDS_APPROVAL)

    @property
    def admissible(self) -> bool:
        return not self.blocking

    @property
    def clean(self) -> bool:
        return not self.reasons

    @property
    def codes(self) -> list[str]:
        return [str(r.code) for r in self.reasons]

    def as_dicts(self) -> list[dict[str, Any]]:
        return [r.as_dict() for r in self.reasons]
