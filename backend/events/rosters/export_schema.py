"""Print the roster template and roster read models as a Zod bundle.

`just py::gen-event-rosters [--check]` wraps this.
"""

import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    # `python -I` leaves the script's directory off sys.path.
    sys.path.append(str(BACKEND_DIR))

from common.zod_export import write_bundle, zod_bundle  # noqa: E402
from events.rosters.schemas import EventRostersApi  # noqa: E402


def bundle() -> dict[str, Any]:
    return zod_bundle(
        EventRostersApi,
        source="backend/events/rosters/schemas.py",
        regen="just py::gen-event-rosters",
    )


if __name__ == "__main__":
    write_bundle(bundle())
