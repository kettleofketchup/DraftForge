"""Actionable signup refusal E2E test data.

Used by frontend/tests/playwright/e2e/events/actionable-refusals.spec.ts.
Created by tests.populate.signup_refusals.populate_signup_refusals_data.

- Org 91 "Signup Refusals Org" with a synthetic Discord server.
- User 9600 hosts every event; 9601-9606 each own one scenario so tests never
  share a signup row. 9606 is not an org member.
"""

from typing import Final

from tests.data.models import TestOrganization, TestUser

SIGNUP_REFUSALS_ORG: TestOrganization = TestOrganization(
    pk=91,
    name="Signup Refusals Org",
    description="Isolated organization for the actionable signup refusal tests.",
    timezone="America/New_York",
)
SIGNUP_REFUSALS_GUILD_ID: Final[str] = "900000000000000091"
SIGNUP_REFUSALS_CHANNEL_ID: Final[str] = "900000000000000191"
SIGNUP_REFUSALS_CHANNEL_LABEL: Final[str] = "Open a rank help ticket"

SIGNUP_REFUSALS_DISCORD_BASE: Final[int] = 910_000_000_000_000_000
SIGNUP_REFUSALS_STEAM_BASE: Final[int] = 391_000_000


def _user(
    pk: int, username: str, nickname: str | None, *, steam: bool = True
) -> TestUser:
    return TestUser(
        pk=pk,
        username=username,
        nickname=nickname,
        discord_id=str(SIGNUP_REFUSALS_DISCORD_BASE + pk),
        steam_id=SIGNUP_REFUSALS_STEAM_BASE + pk if steam else None,
    )


SIGNUP_REFUSALS_HOST: TestUser = _user(9600, "rf_host", "Refusal Host")
# Dota profile below the minimum, unverified MMR and no nickname: three reasons.
SIGNUP_REFUSALS_MULTI: TestUser = _user(9601, "rf_multi", None)
# Missing nickname only; the spec adds one and retries.
SIGNUP_REFUSALS_FIXER: TestUser = _user(9602, "rf_fixer", None)
SIGNUP_REFUSALS_PENDING: TestUser = _user(9603, "rf_pending", None)
SIGNUP_REFUSALS_MANUAL: TestUser = _user(9604, "rf_manual", "Refusal Manual")
# No Friend ID or nickname: the pre-check refuses before the signup form.
SIGNUP_REFUSALS_MODAL: TestUser = _user(9605, "rf_modal", None, steam=False)
# Never joins the org; the members-only scenario refuses them.
SIGNUP_REFUSALS_OUTSIDER: TestUser = _user(9606, "rf_outsider", "Refusal Outsider")

SIGNUP_REFUSALS_USERS: Final[tuple[TestUser, ...]] = (
    SIGNUP_REFUSALS_HOST,
    SIGNUP_REFUSALS_MULTI,
    SIGNUP_REFUSALS_FIXER,
    SIGNUP_REFUSALS_PENDING,
    SIGNUP_REFUSALS_MANUAL,
    SIGNUP_REFUSALS_MODAL,
    SIGNUP_REFUSALS_OUTSIDER,
)
SIGNUP_REFUSALS_NON_MEMBERS: Final[frozenset[int]] = frozenset(
    {SIGNUP_REFUSALS_OUTSIDER.pk}
)

SIGNUP_REFUSALS_MIN_MMR: Final[int] = 4000
SIGNUP_REFUSALS_MULTI_MMR: Final[int] = 1000

EVENT_REFUSE_MULTI: Final[str] = "Refusals: several rules"
EVENT_REFUSE_FIXABLE: Final[str] = "Refusals: fixable, no help channel"
EVENT_PENDING: Final[str] = "Refusals: default approval"
EVENT_MANUAL: Final[str] = "Refusals: manual approval"
EVENT_REFUSE_MODAL: Final[str] = "Refusals: form first, no host fallback"
# Open to anyone; the spec makes it members-only through the edit form.
EVENT_MEMBERS_ONLY: Final[str] = "Refusals: members only"

SIGNUP_REFUSALS_EVENTS: Final[tuple[str, ...]] = (
    EVENT_REFUSE_MULTI,
    EVENT_REFUSE_FIXABLE,
    EVENT_PENDING,
    EVENT_MANUAL,
    EVENT_REFUSE_MODAL,
    EVENT_MEMBERS_ONLY,
)
