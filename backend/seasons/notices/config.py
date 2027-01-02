import re

from pydantic import ValidationError as PydanticValidationError

from seasons import errors
from seasons.notices.catalog import CATALOG, MessageSpec, spec_for
from seasons.notices.schemas import (
    SCHEMA_VERSION,
    MessageConfig,
    NotificationConfig,
    OptionLiteral,
)
from telemetry.logging import get_logger

log = get_logger(__name__)

PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
_CATALOG_KEYS: frozenset[str] = frozenset(spec.key for spec in CATALOG)
# Options stored in a field of the same name, where None means "use the default".
_CHOICES: dict[OptionLiteral, str] = {
    "recipients": "recipients",
    "lead_minutes": "lead times",
}


def _everything_off(reason: str) -> NotificationConfig:
    log.error(
        "season_notification_config_unreadable",
        system="seasons",
        subsystem="notifications",
        reason=reason,
    )
    return NotificationConfig(
        enabled=False, messages=[spec.default.model_copy() for spec in CATALOG]
    )


def _message_off(spec: MessageSpec, reason: str) -> MessageConfig:
    log.error(
        "season_notification_message_unreadable",
        system="seasons",
        subsystem="notifications",
        message_key=spec.key,
        reason=reason,
    )
    return spec.default.model_copy(update={"enabled": False})


def _with_defaults(spec: MessageSpec, message: MessageConfig) -> MessageConfig:
    return message.model_copy(
        update={
            name: (getattr(message, name) or getattr(spec.default, name))
            if name in spec.options
            else None
            for name in _CHOICES
        }
    )


def resolve_config(stored: object) -> NotificationConfig:
    """Read a stored config; anything unreadable is off, never on by default."""
    if not isinstance(stored, dict):
        return _everything_off("not_an_object")
    if stored.get("schema_version") != SCHEMA_VERSION:
        return _everything_off("schema_version")
    entries = stored.get("messages", [])
    if not isinstance(entries, list) or not all(
        isinstance(entry, dict) and isinstance(entry.get("key"), str)
        for entry in entries
    ):
        return _everything_off("messages")
    try:
        config = NotificationConfig.model_validate({**stored, "messages": []})
    except PydanticValidationError:
        return _everything_off("fields")

    found: dict[str, MessageConfig] = {}
    for entry in entries:
        key = entry["key"]
        if key not in _CATALOG_KEYS:
            continue
        if key in found:
            found[key] = _message_off(spec_for(key), "repeated")
            continue
        try:
            found[key] = _with_defaults(
                spec_for(key), MessageConfig.model_validate(entry)
            )
        except PydanticValidationError:
            found[key] = _message_off(spec_for(key), "fields")
    config.messages = [
        found.get(spec.key) or spec.default.model_copy() for spec in CATALOG
    ]
    return config


def _check_custom_text(spec: MessageSpec, text: str) -> None:
    for name in PLACEHOLDER_RE.findall(text):
        if name not in spec.placeholders:
            raise errors.season_error(
                errors.INVALID_REQUEST,
                f"{spec.key}: {{{name}}} cannot be used in this message.",
            )
    if re.search(r"[{}]", PLACEHOLDER_RE.sub("", text)):
        raise errors.season_error(
            errors.INVALID_REQUEST,
            f"{spec.key}: curly braces can only be used around a placeholder.",
        )


def _check_options(spec: MessageSpec, message: MessageConfig) -> None:
    for name, label in _CHOICES.items():
        if getattr(message, name) is not None and name not in spec.options:
            raise errors.season_error(
                errors.INVALID_REQUEST,
                f"{spec.key}: this message has no choice of {label}.",
            )


def normalize_config(data: NotificationConfig) -> NotificationConfig:
    sent = {message.key: message for message in data.messages}
    for message in data.messages:
        spec = spec_for(message.key)
        _check_options(spec, message)
        _check_custom_text(spec, message.custom_text)
    return data.model_copy(
        update={"messages": [sent[spec.key] for spec in CATALOG if spec.key in sent]}
    )
