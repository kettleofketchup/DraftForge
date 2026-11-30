from collections.abc import Sequence

from django.core.checks import Error, Tags, register
from django.db import connections


@register(Tags.database, deploy=True)
def immutable_history_database(
    app_configs: object, *, databases: Sequence[str] | None = None, **kwargs: object
) -> list[Error]:
    return [
        Error(
            "Immutable history requires SQLite UPDATE/DELETE protection; install equivalent protection before using this database.",
            id="tournament.E001",
            obj=alias,
        )
        for alias in (databases if databases is not None else connections)
        if connections[alias].vendor != "sqlite"
    ]
