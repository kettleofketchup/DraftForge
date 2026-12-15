from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from notifications.registry import GROUPS, MESSAGE_TYPES

GROUP_LABEL_MAX = 100
GROUP_DESCRIPTION_MAX = 300
OVERRIDE_FIELDS: dict[str, int] = {
    "label": GROUP_LABEL_MAX,
    "description": GROUP_DESCRIPTION_MAX,
}


def registry_group_keys() -> list[str]:
    return [g.key.value for g in GROUPS]


def registry_message_keys() -> list[str]:
    return [m.key.value for m in MESSAGE_TYPES]


def default_opt_out_groups() -> list[str]:
    return [g.key.value for g in GROUPS if g.opt_outable_default]


def default_essential_keys() -> list[str]:
    return [m.key.value for m in MESSAGE_TYPES if m.essential_default]


_LOCKED_GROUPS: frozenset[str] = frozenset(
    g.key.value for g in GROUPS if g.essential_locked
)


class Granularity(models.TextChoices):
    GROUP = "group", "Per group"
    TYPE = "type", "Per message type"


def _key_list_errors(value: object, known: list[str]) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return ["Must be a list of strings."]
    errors: list[str] = []
    if len(set(value)) != len(value):
        errors.append("Duplicate entries.")
    unknown = sorted(set(value) - set(known))
    if unknown:
        errors.append(f"Unknown: {', '.join(unknown)}.")
    return errors


def _override_errors(value: object) -> list[str]:
    if not isinstance(value, dict):
        return ["Must be an object keyed by group."]
    groups = set(registry_group_keys())
    errors: list[str] = []
    for group, fields in value.items():
        if group not in groups:
            errors.append(f"Unknown group {group!r}.")
            continue
        if not isinstance(fields, dict):
            errors.append(f"{group}: must be an object.")
            continue
        for name, text in fields.items():
            limit = OVERRIDE_FIELDS.get(name)
            if limit is None:
                errors.append(f"{group}: unknown field {name!r}.")
            elif not isinstance(text, str) or not text.strip() or len(text) > limit:
                errors.append(f"{group}.{name}: 1-{limit} non-blank characters.")
    return errors


def _merge_new(
    current: list[str], known: list[str], registry: list[str], defaults: list[str]
) -> list[str]:
    """Keep entries still in the registry; adopt defaults for keys added since `known`."""
    live = set(registry)
    seen = set(known)
    kept = [k for k in current if k in live]
    added = [k for k in defaults if k not in seen and k not in kept]
    return kept + added


class OrgNotificationPolicy(models.Model):
    """An org's notification rules. With no row the registry defaults apply.

    `opt_out_groups` and `essential_keys` are complete sets, not deltas.
    `known_groups`/`known_keys` snapshot the registry at save, so groups and
    types added to the registry later still get their registry defaults.
    """

    organization = models.OneToOneField(
        "org.Organization",
        on_delete=models.CASCADE,
        related_name="notification_policy",
    )
    opt_out_groups = models.JSONField(default=default_opt_out_groups, blank=True)
    essential_keys = models.JSONField(default=default_essential_keys, blank=True)
    group_overrides = models.JSONField(default=dict, blank=True)
    granularity = models.CharField(
        max_length=8, choices=Granularity.choices, default=Granularity.GROUP
    )
    dm_fallback_ephemeral = models.BooleanField(default=True)
    known_groups = models.JSONField(default=registry_group_keys, editable=False)
    known_keys = models.JSONField(default=registry_message_keys, editable=False)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Org notification policy"
        verbose_name_plural = "Org notification policies"

    def __str__(self) -> str:
        return f"Notification policy for org {self.organization_id}"

    def effective_opt_out_groups(self) -> list[str]:
        groups = _merge_new(
            list(self.opt_out_groups or []),
            list(self.known_groups or []),
            registry_group_keys(),
            default_opt_out_groups(),
        )
        return [g for g in groups if g not in _LOCKED_GROUPS]

    def effective_essential_keys(self) -> list[str]:
        return _merge_new(
            list(self.essential_keys or []),
            list(self.known_keys or []),
            registry_message_keys(),
            default_essential_keys(),
        )

    def adopt_registry(self, *, groups: bool, keys: bool) -> None:
        """Mark explicitly set lists as complete for the current registry."""
        if groups:
            self.known_groups = registry_group_keys()
        if keys:
            self.known_keys = registry_message_keys()

    def clean(self) -> None:
        errors: dict[str, list[str]] = {}
        group_errors = _key_list_errors(self.opt_out_groups, registry_group_keys())
        if isinstance(self.opt_out_groups, list):
            locked = sorted(_LOCKED_GROUPS & set(self.opt_out_groups))
            if locked:
                group_errors.append(
                    f"Always delivered, cannot opt out: {', '.join(locked)}."
                )
        if group_errors:
            errors["opt_out_groups"] = group_errors
        key_errors = _key_list_errors(self.essential_keys, registry_message_keys())
        if key_errors:
            errors["essential_keys"] = key_errors
        override_errors = _override_errors(self.group_overrides)
        if override_errors:
            errors["group_overrides"] = override_errors
        if errors:
            raise ValidationError(errors)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if isinstance(self.opt_out_groups, list) and isinstance(
            self.known_groups, list
        ):
            self.opt_out_groups = self.effective_opt_out_groups()
            self.known_groups = registry_group_keys()
        if isinstance(self.essential_keys, list) and isinstance(self.known_keys, list):
            self.essential_keys = self.effective_essential_keys()
            self.known_keys = registry_message_keys()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = {
                *update_fields,
                "opt_out_groups",
                "essential_keys",
                "known_groups",
                "known_keys",
                "updated_at",
            }
        super().save(*args, **kwargs)
