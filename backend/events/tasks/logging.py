import time
from collections.abc import Callable
from typing import Any, TypeVar

from celery.exceptions import Retry
from structlog.contextvars import bind_contextvars, clear_contextvars

from common.internal_client.transport import InternalAPIUnavailable
from telemetry.logging import get_logger

log = get_logger("events.tasks")

T = TypeVar("T")


def _bind_celery_context(
    task_name: str, event_id: int, interaction_id: str | None
) -> None:
    fields = {
        "system": "discord",
        "subsystem": "celery",
        "tags": ["events", "signup"],
        "tags_csv": "events,signup",
        "event_id": event_id,
        "task": task_name,
    }
    if interaction_id is not None:
        fields["interaction_id"] = interaction_id
    bind_contextvars(**fields)


def _celery_bookend_fields(
    task_name: str, event_id: int, interaction_id: str | None, **extra: Any
) -> dict[str, Any]:
    """Build kwargs dict for bookend log lines, dropping None values from interaction_id and extras."""
    fields = {
        "system": "discord",
        "subsystem": "celery",
        "tags_csv": "events,signup",
        "task": task_name,
        "event_id": event_id,
    }
    if interaction_id is not None:
        fields["interaction_id"] = interaction_id
    fields.update({k: v for k, v in extra.items() if v is not None})
    return fields


def _skip_signup_list_unavailable(
    task_name: str, event_id: int, exc: InternalAPIUnavailable, **extra: Any
) -> str:
    log.warning(
        "signup_list_unavailable",
        system="discord",
        subsystem="celery",
        tags=["events", "signup"],
        tags_csv="events,signup",
        task=task_name,
        event_id=event_id,
        error=str(exc),
        **extra,
    )
    return f"Skipped: signup list unavailable for event {event_id}"


def _run_with_bookends(
    task_name: str,
    event_id: int,
    interaction_id: str | None,
    work: Callable[[], T],
    **extra: Any,
) -> T:
    """Wrap a task body with celery_task_started/finished/failed bookend logs.

    `work` is a zero-arg callable returning the task's return value. Extra
    contextvar fields (e.g. user_id) are merged into the bookend kwargs. A
    ``Retry`` raised by the body logs celery_task_retry instead of a bookend.
    """
    _bind_celery_context(task_name, event_id, interaction_id)
    fields = _celery_bookend_fields(task_name, event_id, interaction_id, **extra)
    log.info("celery_task_started", **fields)
    started = time.monotonic()
    failed = False
    retried = False
    try:
        return work()
    except Retry:
        retried = True
        log.info("celery_task_retry", **fields)
        raise
    except Exception as exc:
        failed = True
        log.error(
            "celery_task_failed",
            error=str(exc),
            error_type=type(exc).__name__,
            exc_info=True,
            **fields,
        )
        raise
    finally:
        if not failed and not retried:
            log.info(
                "celery_task_finished",
                duration_ms=round((time.monotonic() - started) * 1000),
                **fields,
            )
        clear_contextvars()
