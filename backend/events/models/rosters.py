"""Per-event rosters materialized from roster_template, and their special seats."""

from django.conf import settings
from django.db import models

from events.constants import SeatFillMode, SeatKind
from events.models.event import Event


class EventRoster(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="rosters")
    key = models.SlugField(max_length=32)
    name = models.CharField(max_length=64)
    order = models.PositiveSmallIntegerField(default=0)
    # Null: unlimited, like a null max_players.
    capacity = models.PositiveIntegerField(null=True, blank=True)
    # GateSpec dicts (events.rosters.schemas).
    gates = models.JSONField(default=list, blank=True)
    # Null: the event's own tournament.
    tournament = models.ForeignKey(
        "tournament.Tournament",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="event_rosters",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "key"], name="unique_event_roster_key"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_id}:{self.key}"


class EventRosterSeat(models.Model):
    roster = models.ForeignKey(
        EventRoster, on_delete=models.CASCADE, related_name="seats"
    )
    kind = models.CharField(max_length=16, choices=SeatKind.choices)
    label = models.CharField(max_length=64, blank=True, default="")
    role_id = models.CharField(max_length=20, blank=True, default="")
    held_for_discord_id = models.CharField(max_length=20, blank=True, default="")
    held_for_note = models.CharField(max_length=200, blank=True, default="")
    fill_mode = models.CharField(
        max_length=16, choices=SeatFillMode.choices, default=SeatFillMode.STAFF_GRANT
    )
    maybe_allowed = models.BooleanField(default=False)
    signup = models.OneToOneField(
        "events.EventSignup",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="roster_seat",
    )
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    granted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(kind=SeatKind.PRIORITY) | ~models.Q(role_id=""),
                name="roster_priority_seat_has_role",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.roster_id}:{self.kind}:{self.pk}"
