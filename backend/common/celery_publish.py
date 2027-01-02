"""Publish a Celery task without waiting on a hung broker."""

from typing import Any

_BROKER_TIMEOUT_S = 0.5


def publish_task(task: Any, args: list[Any], countdown: int) -> None:
    celery_app = task.app
    transport = dict(celery_app.conf.broker_transport_options or {})
    transport.update(
        socket_connect_timeout=_BROKER_TIMEOUT_S, socket_timeout=_BROKER_TIMEOUT_S
    )
    with celery_app.connection_for_write(
        connect_timeout=_BROKER_TIMEOUT_S, transport_options=transport
    ) as conn:
        task.apply_async(args=args, countdown=countdown, retry=False, connection=conn)
