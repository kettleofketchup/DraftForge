"""Checkpoints recorded before the available pool was captured (context v1)."""

from typing import Any

from django.db import connections

from draft.models import DraftCheckpoint, DraftHistoryRun
from draft.models.history import _CONTEXT_KEYS_V1


def insert_v1_checkpoint(
    *,
    run: DraftHistoryRun,
    sequence: int,
    kind: str,
    context: dict[str, Any],
    **fields: Any,
) -> DraftCheckpoint:
    """Raw INSERT bypassing ``clean()``, which rejects v1 on create."""
    if set(context) != _CONTEXT_KEYS_V1 or context["schema_version"] != 1:
        raise ValueError("insert_v1_checkpoint needs a v1 context.")
    using = run._state.db or "default"
    connection = connections[using]
    row = DraftCheckpoint(
        run=run, sequence=sequence, kind=kind, context=context, **fields
    )
    columns = DraftCheckpoint._meta.concrete_fields
    values = [
        field.get_db_prep_save(field.pre_save(row, add=True), connection)
        for field in columns
    ]
    quote = connection.ops.quote_name
    sql = "INSERT INTO {} ({}) VALUES ({})".format(
        quote(DraftCheckpoint._meta.db_table),
        ", ".join(quote(field.column) for field in columns),
        ", ".join(["%s"] * len(columns)),
    )
    with connection.cursor() as cursor:
        cursor.execute(sql, values)
    return DraftCheckpoint.objects.using(using).get(pk=row.pk)
