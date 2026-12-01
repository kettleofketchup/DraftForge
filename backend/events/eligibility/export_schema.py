"""Export the signup eligibility wire contract without initializing Django."""

import sys
import types
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.append(str(BACKEND_DIR))

# Bypass the eager evaluator facade for standalone transport code generation.
for _name, _path in (
    ("events", BACKEND_DIR / "events"),
    ("events.eligibility", BACKEND_DIR / "events" / "eligibility"),
):
    if _name not in sys.modules:
        _package = types.ModuleType(_name)
        _package.__path__ = [str(_path)]
        sys.modules[_name] = _package

from common.zod_export import write_bundle, zod_bundle  # noqa: E402
from events.eligibility.schemas import EligibilityApi  # noqa: E402


def bundle() -> dict[str, Any]:
    return zod_bundle(
        EligibilityApi,
        source="backend/events/eligibility/schemas.py",
        regen="just py::gen-signup-eligibility",
    )


if __name__ == "__main__":
    write_bundle(bundle())
