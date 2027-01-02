"""Record facts a season may message about. Never fails the action that emits them."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from django.db import transaction
from django.utils import timezone

from common.celery_publish import publish_task
from seasons.models import Season, SeasonMatch, SeasonNotice
from seasons.models.choices import ChannelState
from seasons.notices.catalog import spec_for
from seasons.notices.config import post_channel, resolve_config, sends_dm
from seasons.notices.schemas import MessageConfig, NoticeFacts, NotificationConfig
from seasons.services.audit import Actor, actor_id
from seasons.tasks import deliver_season_notice
from seasons.types import SeasonMessageKeyLiteral
from telemetry.logging import get_logger

log = get_logger(__name__)

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class NoticeItem:
    key: SeasonMessageKeyLiteral
    # Identifies the fact within its message type; a changed fact needs a new value.
    unique: str
    facts: NoticeFacts
    expires_at: datetime | None = None

    @property
    def notice_key(self) -> str:
        return f"{self.key}:{self.unique}"


def stamp(at: datetime) -> int:
    """Epoch microseconds."""
    return (at - _EPOCH) // timedelta(microseconds=1)


def channel_state(
    config: NotificationConfig, message: MessageConfig, *, channel_only: bool
) -> ChannelState | None:
    """The state a new notice starts in, or None when it would send nothing."""
    if post_channel(config, message) is not None:
        return ChannelState.PENDING
    return ChannelState.NONE if sends_dm(message) and not channel_only else None


def notice_fields(
    item: NoticeItem, state: ChannelState, now: datetime
) -> dict[str, object]:
    return {
        "channel_state": state,
        "message_key": item.key,
        "facts": item.facts.model_dump(mode="json", exclude_none=True),
        "next_attempt_at": now,
        "expires_at": item.expires_at or now + spec_for(item.key).expires_after,
    }


def time_changed_item(
    match: SeasonMatch,
    before: datetime,
    actor: Actor,
    now: datetime,
    *,
    by_staff: bool,
) -> NoticeItem:
    """``match`` already has its new time; ``before`` is the old one."""
    return NoticeItem(
        key="season.match_time_changed",
        unique=f"{match.pk}:{stamp(now)}",
        facts=NoticeFacts(
            match_id=match.pk,
            actor_id=actor_id(actor),
            old_time=before,
            new_time=match.scheduled_at,
            by_staff=by_staff,
        ),
    )


def _publish(season_id: int, notice_ids: list[int]) -> None:
    for position, notice_id in enumerate(notice_ids):
        try:
            publish_task(deliver_season_notice, [notice_id], 0)
        except Exception:
            # Stop here: each try against a hung broker costs a timeout.
            # The sweep queues the rest.
            log.warning(
                "season_notice_enqueue_failed",
                system="seasons",
                subsystem="notices",
                season_id=season_id,
                notice_id=notice_id,
                left_for_sweep=len(notice_ids) - position,
                exc_info=True,
            )
            return


def _record(season: Season, items: Sequence[NoticeItem]) -> None:
    config = resolve_config(season.notifications)
    if not config.enabled:
        return
    wanted = {message.key: message for message in config.messages if message.enabled}
    now = timezone.now()
    created_ids: list[int] = []
    with transaction.atomic():
        for item in items:
            message = wanted.get(item.key)
            if message is None:
                continue
            state = channel_state(
                config, message, channel_only=bool(item.facts.channel_only)
            )
            if state is None:
                continue
            notice, created = SeasonNotice.objects.get_or_create(
                key=item.notice_key,
                defaults={
                    "season": season,
                    "enqueued_at": now,
                    **notice_fields(item, state, now),
                },
            )
            if created:
                created_ids.append(notice.pk)
    if created_ids:
        season_id = season.pk
        transaction.on_commit(lambda: _publish(season_id, created_ids), robust=True)


def emit_many(season: Season, items: Sequence[NoticeItem]) -> None:
    """Call inside the action's transaction, with a freshly read season."""
    if not items:
        return
    try:
        _record(season, items)
    except Exception:
        log.exception(
            "season_notice_emit_failed",
            system="seasons",
            subsystem="notices",
            season_id=season.pk,
            message_keys=sorted({item.key for item in items}),
        )


def emit(season: Season, item: NoticeItem) -> None:
    emit_many(season, [item])
