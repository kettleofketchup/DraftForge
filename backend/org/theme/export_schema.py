"""Print the organization theme API models as a Zod bundle for zod-from-json-schema.mjs.

`just py::gen-org-theme-api [--check]` wraps this.
"""

import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    # `python -I` leaves the script's directory off sys.path.
    sys.path.append(str(BACKEND_DIR))

from common.zod_export import write_bundle, zod_bundle  # noqa: E402
from org.theme.schemas import OrgThemeApi  # noqa: E402


def bundle() -> dict[str, Any]:
    return zod_bundle(
        OrgThemeApi,
        source="backend/org/theme/schemas.py",
        regen="just py::gen-org-theme-api",
    )


if __name__ == "__main__":
    write_bundle(bundle())
