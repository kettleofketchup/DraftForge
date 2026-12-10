"""Print every shipped catalog and snapshot, per game, as a Zod bundle with data.

`just py::gen-herodraft-archive [--check]` wraps this.
"""

import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    # `python -I` leaves the script's directory off sys.path.
    sys.path.append(str(BACKEND_DIR))

from common.zod_export import write_bundle, zod_bundle  # noqa: E402
from draft.catalogs.registry import CatalogRegistry, get_registry  # noqa: E402
from draft.catalogs.schemas import ShippedArchive  # noqa: E402

REGEN_COMMAND = "just py::gen-herodraft-archive"


def archive(registry: CatalogRegistry) -> ShippedArchive:
    return ShippedArchive(games=registry.archive_games())


def bundle() -> dict[str, Any]:
    return zod_bundle(
        ShippedArchive,
        source="backend/draft/catalogs/data/",
        regen=REGEN_COMMAND,
        data=archive(get_registry()),
        data_name="SHIPPED_ARCHIVE",
    )


if __name__ == "__main__":
    write_bundle(bundle())
