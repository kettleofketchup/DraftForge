"""Organization site settings, parsed once from the environment.

`backend.settings` (web) and `config.settings_celery` (worker) both use
`OrgSitesConfig.from_env()`, so they cannot disagree.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured

_LABEL = r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
_DOMAIN_RE = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")


@dataclass(frozen=True)
class OrgSitesConfig:
    base_domain: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> OrgSitesConfig:
        env = os.environ if env is None else env
        base_domain = env.get("ORG_SITE_BASE_DOMAIN", "").strip()
        if base_domain and not _DOMAIN_RE.fullmatch(base_domain):
            raise ImproperlyConfigured(
                "ORG_SITE_BASE_DOMAIN must be a bare lowercase domain without a "
                f"scheme, port or leading dot, got {base_domain!r}"
            )
        return cls(base_domain=base_domain)
