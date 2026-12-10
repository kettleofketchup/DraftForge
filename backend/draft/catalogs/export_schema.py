"""Print the hero-draft configuration wire models as a Zod bundle.

`just py::gen-herodraft-config [--check]` wraps this.
"""

import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    # `python -I` leaves the script's directory off sys.path.
    sys.path.append(str(BACKEND_DIR))

from common.zod_export import write_bundle, zod_bundle  # noqa: E402
from draft.catalogs.schemas import HeroDraftConfigurationApi  # noqa: E402

REGEN_COMMAND = "just py::gen-herodraft-config"
# Organizer-written selections stay strict; server responses accept additive fields.
REQUEST_MODELS = frozenset({"PresetSelection"})


def bundle() -> dict[str, Any]:
    result = zod_bundle(
        HeroDraftConfigurationApi,
        source="backend/draft/catalogs/schemas.py",
        regen=REGEN_COMMAND,
    )
    for name, schema in result["schema"]["$defs"].items():
        if name not in REQUEST_MODELS:
            schema.pop("additionalProperties", None)
    return result


if __name__ == "__main__":
    write_bundle(bundle())
