from __future__ import annotations

import hashlib
import json
import math
from typing import TYPE_CHECKING

from pydantic import ValidationError

from .schemas import DraftConfiguration, PresetSelection

if TYPE_CHECKING:
    from .registry import CatalogRegistry


class ConfigurationError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail)


def _check_json(value: object, *, max_depth: int, depth: int = 0) -> None:
    if depth > max_depth:
        raise ConfigurationError(
            "configuration_too_large", "Configuration exceeds its depth limit."
        )
    if type(value) is dict:
        for key, child in value.items():
            if type(key) is not str:
                raise ConfigurationError(
                    "invalid_configuration", "JSON object keys must be strings."
                )
            _check_json(child, max_depth=max_depth, depth=depth + 1)
    elif type(value) is list:
        for child in value:
            _check_json(child, max_depth=max_depth, depth=depth + 1)
    elif type(value) not in (str, int, float, bool, type(None)) or (
        type(value) is float and not math.isfinite(value)
    ):
        raise ConfigurationError(
            "invalid_configuration", "Configuration must contain finite JSON values."
        )


def canonical_digest(value: object) -> str:
    """Hash JSON hero records, ordered pool IDs or expanded team/action entries."""
    try:
        _check_json(value, max_depth=12)
        encoded = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        if isinstance(exc, ConfigurationError):
            raise
        raise ConfigurationError(
            "invalid_configuration", "Invalid canonical JSON payload."
        ) from exc
    return hashlib.sha256(encoded).hexdigest()


def _guard(raw: object, *, max_bytes: int, max_depth: int) -> None:
    try:
        _check_json(raw, max_depth=max_depth)
        if (
            len(json.dumps(raw, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            > max_bytes
        ):
            raise ConfigurationError(
                "configuration_too_large", "Configuration exceeds its byte limit."
            )
    except (ValueError, TypeError, OverflowError, RecursionError) as exc:
        if isinstance(exc, ConfigurationError):
            raise
        raise ConfigurationError(
            "invalid_configuration", "Configuration is not valid JSON."
        ) from exc


def validate_selection(raw: object) -> PresetSelection:
    _guard(raw, max_bytes=4096, max_depth=4)
    try:
        return PresetSelection.model_validate(raw)
    except ValidationError as exc:
        raise ConfigurationError(
            "invalid_configuration", "Invalid preset selection."
        ) from exc


def validate_snapshot(
    raw: object, *, registry: CatalogRegistry | None = None
) -> DraftConfiguration:
    _guard(raw, max_bytes=262144, max_depth=12)
    try:
        snapshot = DraftConfiguration.model_validate(raw)
    except ValidationError as exc:
        raise ConfigurationError(
            "invalid_configuration", "Invalid draft configuration snapshot."
        ) from exc
    # Import here avoids the leaf validation/registry dependency cycle.
    if registry is None:
        from .registry import get_registry

        registry = get_registry()
    return registry.recognize(snapshot)
