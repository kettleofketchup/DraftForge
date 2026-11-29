import json
import math

from pydantic import ValidationError

from org.api_connections.limits import CONFIG_BYTES
from org.api_connections.types import ConnectionConfig

# Codes raised by the model validators, most specific first.
_PRIORITY = ("secret_like_literal", "config_too_large")


class ConnectionConfigError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _check_json(value: object, *, depth: int = 0) -> None:
    if depth > 16:
        raise ConnectionConfigError("config_too_large")
    if type(value) is dict:
        for key, child in value.items():
            if type(key) is not str:
                raise ConnectionConfigError("invalid_config")
            _check_json(child, depth=depth + 1)
    elif type(value) is list:
        for child in value:
            _check_json(child, depth=depth + 1)
    elif type(value) not in (str, int, float, bool, type(None)) or (
        type(value) is float and not math.isfinite(value)
    ):
        raise ConnectionConfigError("invalid_config")


def _error_code(exc: ValidationError) -> str:
    types = {error["type"] for error in exc.errors(include_url=False)}
    return next((code for code in _PRIORITY if code in types), "invalid_config")


def validate_connection_config(raw: dict[str, object]) -> ConnectionConfig:
    try:
        _check_json(raw)
        if type(raw) is not dict:
            raise ConnectionConfigError("invalid_config")
        if (
            len(json.dumps(raw, ensure_ascii=False, allow_nan=False).encode())
            > CONFIG_BYTES
        ):
            raise ConnectionConfigError("config_too_large")
        config = ConnectionConfig.model_validate(raw)
    except ConnectionConfigError:
        raise
    except ValidationError as exc:
        raise ConnectionConfigError(_error_code(exc)) from None
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise ConnectionConfigError("invalid_config") from None
    return config.model_copy(
        update={
            "name": config.name.strip(),
            "operations": sorted(set(config.operations)),
        }
    )
