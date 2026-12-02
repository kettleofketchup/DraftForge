import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[3]
if str(BACKEND_DIR) not in sys.path:
    sys.path.append(str(BACKEND_DIR))

from django.core.management.base import BaseCommand  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from common.zod_export import write_bundle, zod_bundle  # noqa: E402
from org.api_connections.consent_types import (  # noqa: E402
    ConsentChallengeRequest,
    ConsentHello,
    ConsentState,
    ConsentWithdraw,
)


class ConsentWireModels(BaseModel):
    state: ConsentState
    challenge_request: ConsentChallengeRequest
    hello: ConsentHello
    withdraw: ConsentWithdraw


def bundle() -> dict[str, Any]:
    return zod_bundle(
        ConsentWireModels,
        source="backend/org/api_connections/consent_types.py",
        regen="just py::gen-org-consent-types",
    )


class Command(BaseCommand):
    def handle(self, *args: str, **options: Any) -> None:
        write_bundle(bundle(), out=self.stdout)


if __name__ == "__main__":
    write_bundle(bundle())
