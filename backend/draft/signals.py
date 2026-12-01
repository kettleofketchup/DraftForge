from asgiref.sync import async_to_sync
from cacheops.invalidation import invalidate_dict
from channels import layers
from django.db import transaction
from django.db.models.signals import pre_delete, pre_save
from django.dispatch import receiver

from app.cache_utils import invalidate_after_commit
from app.models import CustomUser
from draft.models import Draft, DraftRound, HeroDraft
from draft.services.configuration.reset import reset_for_slot_change
from draft.services.hero_chat import (
    chat_roster_field,
    schedule_roster_tenure,
)
from telemetry.logging import get_logger
from tournament.models import Game, Team

log = get_logger(__name__)


def herodraft_chat_roster_tenure(
    sender: type,
    instance: Team | CustomUser,
    action: str,
    pk_set: set[int] | None,
    reverse: bool = False,
    using: str = "default",
    **kwargs: object,
) -> None:
    """Write chat tenure for every roster edit, forward and reverse."""
    if action == "pre_clear":
        if reverse:
            before = (
                Team.members.through.objects.using(using)
                .nocache()
                .filter(customuser=instance)
                .values_list("team_id", flat=True)
            )
        else:
            before = (
                Team.members.through.objects.using(using)
                .nocache()
                .filter(team=instance)
                .values_list("customuser_id", flat=True)
            )
        instance._chat_tenure_before_clear = set(before)  # type: ignore[union-attr]
        return
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    if action == "post_clear":
        changed: set[int] = set(getattr(instance, "_chat_tenure_before_clear", set()))
        instance._chat_tenure_before_clear = set()  # type: ignore[union-attr]
    else:
        changed = set(pk_set or ())
    if reverse:
        schedule_roster_tenure(changed, [instance.pk])
    else:
        schedule_roster_tenure([instance.pk], changed)


@receiver(
    pre_delete,
    sender="tournament.Team",
    dispatch_uid="draft_invalidate_rounds_for_deleted_team",
)
def invalidate_rounds_for_deleted_team(
    sender: type[Team], instance: Team, **kwargs: object
) -> None:
    """SET_NULL on drafting_team is a plain UPDATE that cacheops never sees."""
    draft_ids = sorted(
        set(
            DraftRound.objects.nocache()
            .filter(drafting_team=instance)
            .values_list("draft_id", flat=True)
        )
    )
    if not draft_ids:
        return
    log.debug(
        "draft_rounds_team_deleted",
        system="tournament",
        subsystem="draft",
        team_id=instance.pk,
        draft_ids=draft_ids,
    )
    drafts = list(Draft.objects.nocache().filter(pk__in=draft_ids))

    def _invalidate_rounds() -> None:
        for draft_id in draft_ids:
            invalidate_dict(DraftRound, {"draft_id": draft_id})

    transaction.on_commit(_invalidate_rounds)
    invalidate_after_commit(*drafts)


@receiver(
    pre_save,
    sender="tournament.Game",
    dispatch_uid="draft_reset_herodraft_on_team_change",
)
def reset_herodraft_on_team_change(
    sender: type[Game], instance: Game, **kwargs: object
) -> None:
    """Issue #235: reset in place without converting the catalog snapshot."""
    if instance.pk is None:
        return
    using = kwargs.get("using", "default")
    effective = sender.objects.using(using).nocache().filter(pk=instance.pk).first()
    if effective is None:
        return
    stored_slots = (effective.radiant_team_id, effective.dire_team_id)
    written = kwargs.get("update_fields")
    for field in ("radiant_team", "dire_team", "tournament"):
        attname = f"{field}_id"
        if written is None or field in written or attname in written:
            setattr(effective, attname, getattr(instance, attname))
    if (effective.radiant_team_id, effective.dire_team_id) == stored_slots:
        return
    draft_pk = (
        HeroDraft.objects.using(using)
        .nocache()
        .filter(game_id=instance.pk)
        .values_list("pk", flat=True)
        .first()
    )
    if draft_pk is None:
        return
    draft = reset_for_slot_change(effective)
    event_type = "draft_reset" if draft is not None else "draft_invalidated"
    transaction.on_commit(
        lambda: _broadcast_draft_event(draft_pk, event_type, instance.pk),
        using=using,
        robust=True,
    )


def _broadcast_draft_event(draft_pk: int, event_type: str, game_id: int) -> None:
    """Send a HeroDraftConsumer event to the draft's channel group.

    Best-effort: a missing channel layer (tests, fallback to in-memory)
    or send failure must NOT raise — the data-integrity guarantees are
    the row updates that already committed, not the broadcast.
    """
    try:
        channel_layer = layers.get_channel_layer()
        if channel_layer is None:
            return
        async_to_sync(channel_layer.group_send)(
            f"herodraft_{draft_pk}",
            {
                "type": "herodraft.event",
                "event_type": event_type,
                "event_id": None,
                "draft_team": None,
                "metadata": {
                    "reason": "teams_changed",
                    "game_id": game_id,
                },
                "timestamp": None,
                **chat_roster_field(draft_pk, event_type),
            },
        )
    except Exception as exc:
        log.warning(
            "herodraft_broadcast_failed",
            system="app",
            subsystem="signals",
            event_type=event_type,
            herodraft_id=draft_pk,
            error=str(exc),
        )
