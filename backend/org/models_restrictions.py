"""Staff-set RSVP restrictions on org members. Rows are never deleted."""

from __future__ import annotations

import datetime

from django.conf import settings
from django.core.validators import MaxLengthValidator
from django.db import models
from django.db.models import Q

RESTRICTION_REASON_MAX_LENGTH = 500


class MemberRsvpRestrictionQuerySet(models.QuerySet["MemberRsvpRestriction"]):
    def active(self, now: datetime.datetime) -> MemberRsvpRestrictionQuerySet:
        return self.filter(lifted_at__isnull=True).filter(
            Q(expires_at__isnull=True) | Q(expires_at__gt=now)
        )


class MemberRsvpRestriction(models.Model):
    org_user = models.ForeignKey(
        "org.OrgUser",
        on_delete=models.CASCADE,
        related_name="rsvp_restrictions",
    )
    reason = models.TextField(
        validators=[MaxLengthValidator(RESTRICTION_REASON_MAX_LENGTH)]
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(
        null=True, blank=True, help_text="Empty means until lifted"
    )
    lifted_at = models.DateTimeField(null=True, blank=True)
    lifted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    objects = MemberRsvpRestrictionQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["org_user", "lifted_at"])]

    def __str__(self) -> str:
        return f"RSVP restriction {self.pk} on org user {self.org_user_id}"

    def is_active(self, now: datetime.datetime) -> bool:
        return self.lifted_at is None and (
            self.expires_at is None or self.expires_at > now
        )
