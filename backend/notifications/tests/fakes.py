"""Test doubles for sender tests that do not need a real notifications backend."""

import itertools
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any
from unittest import mock

from notifications.schemas import PlanItem, PlanResponse, RecipientRef, RecordResponse


@contextmanager
def plan_everyone(discord_ids: Mapping[int, str]) -> Iterator[mock.MagicMock]:
    """Plan every recipient as ``send`` with the given Discord id; accept every record.

    Yields the ``record_results_remote`` mock.
    """
    ids = itertools.count(1)

    def plan(key: str, refs: Sequence[RecipientRef], **kwargs: Any) -> PlanResponse:
        return PlanResponse(
            message_key=key,
            items=[
                PlanItem(
                    index=index,
                    user_id=ref.user_id,
                    outcome="send",
                    delivery_id=next(ids),
                    discord_user_id=discord_ids.get(ref.user_id or 0, ""),
                )
                for index, ref in enumerate(refs)
            ],
            essential=False,
            dm_fallback_ephemeral=True,
        )

    with (
        mock.patch("notifications.dispatch.plan_deliveries_remote", side_effect=plan),
        mock.patch(
            "notifications.dispatch.record_results_remote",
            return_value=RecordResponse(updated=0, ignored=0),
        ) as record,
    ):
        yield record
