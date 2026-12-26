import re
from datetime import timedelta
from typing import Final, Literal

from django.conf import settings

from orgsites.site_urls import canonical_hosts

LABEL_MIN: Final = 3
LABEL_MAX: Final = 30
HOLD: Final = timedelta(days=90)
MAX_NAMES: Final = 4

RESERVED: Final[frozenset[str]] = frozenset(
    """
    www api admin app apps mail email smtp imap pop mx ns ns1 ns2 dns ftp ssh
    vpn docs doc help support status blog changelog static assets cdn media img
    images files auth login logout signup register account accounts oauth sso id
    discord steam dota deadlock valve draftforge df site sites org orgs
    organization organizations event events league leagues tournament
    tournaments user users billing pay security abuse postmaster webmaster root
    internal backend frontend nginx redis grafana metrics dev staging stage prod
    production test tests demo preview localhost local autoconfig autodiscover
    """.split()
)

_LABEL: Final = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?")
_RESERVED_PATTERN: Final = re.compile(
    r"pr-[0-9]+|preview-.*|staging-.*|test-.*|s[0-9]+"
)

LabelErrorCode = Literal[
    "invalid_label", "reserved_label", "label_taken", "too_many_held"
]

_DETAILS: Final[dict[LabelErrorCode, str]] = {
    "invalid_label": (
        f"Use {LABEL_MIN} to {LABEL_MAX} lowercase letters, digits and hyphens. "
        "Enter only the name, not the whole address. It cannot start or end with "
        "a hyphen, be only digits, or have hyphens as its third and fourth characters."
    ),
    "reserved_label": "This name is reserved.",
    "label_taken": "This name is already taken.",
    "too_many_held": (
        f"An organization can have at most {MAX_NAMES} names, including names on hold."
    ),
}


class LabelError(Exception):
    def __init__(self, code: LabelErrorCode) -> None:
        self.code: LabelErrorCode = code
        self.detail: str = _DETAILS[code]
        super().__init__(self.detail)


def normalize_label(raw: str) -> str:
    label = raw.strip().lower()
    if (
        not LABEL_MIN <= len(label) <= LABEL_MAX
        or not _LABEL.fullmatch(label)
        or label.isdigit()
        or label[2:4] == "--"
    ):
        raise LabelError("invalid_label")
    return label


def check_reserved(label: str) -> None:
    if label in RESERVED or _RESERVED_PATTERN.fullmatch(label):
        raise LabelError("reserved_label")
    base = settings.ORG_SITE_BASE_DOMAIN
    if base and f"{label}.{base}" in canonical_hosts():
        raise LabelError("reserved_label")
