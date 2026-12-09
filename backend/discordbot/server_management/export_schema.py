import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
if str(BACKEND_DIR) not in sys.path:
    sys.path.append(str(BACKEND_DIR))

from common.zod_export import write_bundle, zod_bundle  # noqa: E402
from discordbot.server_management.schemas_channels import (  # noqa: E402
    DiscordTeamChannelsApi,
)


def _optional_request_defaults(schema: dict[str, Any]) -> None:
    for model in schema["$defs"].values():
        if model.get("additionalProperties") is not False:
            continue
        required = set(model.get("required", []))
        for name, field in model.get("properties", {}).items():
            if name not in required:
                field.pop("default", None)


def bundle() -> dict[str, Any]:
    result = zod_bundle(
        DiscordTeamChannelsApi,
        source="backend/discordbot/server_management/schemas_channels.py",
        regen="just py::gen-discord-server-management-api",
    )
    _optional_request_defaults(result["schema"])
    return result


if __name__ == "__main__":
    write_bundle(bundle())
