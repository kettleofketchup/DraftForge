from collections.abc import Collection, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import get_ident

from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper

GUARDED_ROUND_FIELDS: frozenset[str] = frozenset(
    {
        "draft",
        "draft_id",
        "captain",
        "captain_id",
        "choice",
        "choice_id",
        "drafting_team",
        "drafting_team_id",
        "pick_number",
        "pick_phase",
        "was_tie",
        "tie_roll_data",
        "committed_checkpoint",
        "committed_checkpoint_id",
    }
)


class DraftActionRequired(RuntimeError):
    code = "use_draft_action"

    def __init__(self) -> None:
        super().__init__(
            "Draft round picks and assignments must go through a draft action."
        )


@dataclass(frozen=True)
class _RoundWriteOwner:
    using: str
    connection: BaseDatabaseWrapper
    thread_id: int = field(default_factory=get_ident)


_owner: ContextVar[_RoundWriteOwner | None] = ContextVar(
    "draft_round_write_owner", default=None
)


@contextmanager
def _owned_round_writes(using: str = "default") -> Iterator[None]:
    token = _owner.set(_RoundWriteOwner(using, connections[using]))
    try:
        yield
    finally:
        _owner.reset(token)


def round_writes_owned(using: str) -> bool:
    owner = _owner.get()
    return (
        owner is not None
        and owner.using == using
        and owner.thread_id == get_ident()
        and owner.connection is connections[using]
    )


def require_round_write(fields: Collection[str], using: str) -> None:
    if set(fields) & GUARDED_ROUND_FIELDS and not round_writes_owned(using):
        raise DraftActionRequired
