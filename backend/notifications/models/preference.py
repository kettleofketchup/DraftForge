from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from notifications.registry import GROUPS, MESSAGE_TYPES

GROUP_PREFIX = "group:"
TYPE_PREFIX = "type:"


def group_scope(group: str) -> str:
    return f"{GROUP_PREFIX}{group}"


def type_scope(key: str) -> str:
    return f"{TYPE_PREFIX}{key}"


def scope_is_valid(scope: str) -> bool:
    if scope.startswith(GROUP_PREFIX):
        return scope.removeprefix(GROUP_PREFIX) in {g.key.value for g in GROUPS}
    if scope.startswith(TYPE_PREFIX):
        return scope.removeprefix(TYPE_PREFIX) in {m.key.value for m in MESSAGE_TYPES}
    return False


class NotificationPreference(models.Model):
    """A member's opt-out for one group or type, everywhere (no org) or in one org."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notification_preferences",
    )
    organization = models.ForeignKey(
        "org.Organization",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="notification_preferences",
    )
    scope = models.CharField(max_length=64)
    opted_out = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "organization", "scope"],
                condition=Q(organization__isnull=False),
                name="notifpref_user_org_scope_uniq",
            ),
            models.UniqueConstraint(
                fields=["user", "scope"],
                condition=Q(organization__isnull=True),
                name="notifpref_user_global_scope_uniq",
            ),
            models.CheckConstraint(
                condition=Q(scope__startswith=GROUP_PREFIX)
                | Q(scope__startswith=TYPE_PREFIX),
                name="notifpref_scope_prefix",
            ),
        ]

    def __str__(self) -> str:
        where = self.organization_id or "global"
        return f"{self.user_id} {self.scope}@{where} opted_out={self.opted_out}"

    def clean(self) -> None:
        if not scope_is_valid(self.scope):
            raise ValidationError({"scope": f"Unknown scope {self.scope!r}."})
