from __future__ import annotations

from collections.abc import Callable, Collection, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from importlib import import_module
from threading import get_ident
from types import ModuleType
from typing import Any

from cacheops.invalidation import invalidate_dict, invalidate_obj
from django.apps import apps
from django.db import connections, models, router, transaction

from tournament.services.team_state_recording import team_state_change

_post_actions: ContextVar[
    list[tuple[type[models.Model], models.Model, str, set[int], bool, str]] | None
] = ContextVar("roster_post_actions", default=None)

_capabilities: ContextVar[
    tuple[tuple[type[models.Model], str, int, object, frozenset[int]], ...]
] = ContextVar("roster_write_capabilities", default=())


# tournament.models and tournament.signals import this module, so resolve lazily.
def _team_model() -> type[models.Model]:
    return apps.get_model("tournament", "Team")


def _tournament_signals() -> ModuleType:
    return import_module("tournament.signals")


# draft.signals imports tournament.models; draft may also be uninstalled.
def _tenure_handler() -> Callable[..., None] | None:
    if not apps.is_installed("draft"):
        return None
    return import_module("draft.signals").herodraft_chat_roster_tenure


@contextmanager
def relation_write(
    model: type[models.Model], using: str, ids: Collection[int]
) -> Iterator[None]:
    capability = (model, using, get_ident(), connections[using], frozenset(ids))
    token = _capabilities.set((*_capabilities.get(), capability))
    try:
        yield
    finally:
        _capabilities.reset(token)


def require_relation_write(
    model: type[models.Model], using: str, ids: Collection[int]
) -> None:
    wanted = set(ids)
    if not wanted:
        return
    for candidate, db, thread, connection, allowed in reversed(_capabilities.get()):
        if (
            candidate is model
            and db == using
            and thread == get_ident()
            and connection is connections[using]
            and wanted <= allowed
        ):
            return
    raise RuntimeError("Roster writes require the recorded related manager.")


def relation_owner_ids(
    manager: Any, objs: Collection[Any], using: str, op: str
) -> set[int]:
    if not manager.reverse:
        return {manager.instance.pk}
    targets = {obj.pk if isinstance(obj, models.Model) else obj for obj in objs}
    if op in ("add", "remove"):
        return targets
    current = set(
        manager.through.objects.using(using)
        .nocache()
        .filter(**{manager.source_field_name: manager.instance})
        .values_list(f"{manager.target_field_name}_id", flat=True)
    )
    if op == "set":
        return current ^ targets
    return current | targets


@contextmanager
def roster_operation(manager: Any, objs: Collection[Any], op: str) -> Iterator[None]:
    using = router.db_for_write(manager.through, instance=manager.instance)
    with transaction.atomic(using=using):
        ids = relation_owner_ids(manager, objs, using, op)
        if manager.through._meta.db_table == "app_tournament_users":
            team_ids = list(
                _team_model()
                .objects.using(using)
                .nocache()
                .filter(tournament_id__in=ids, placement__isnull=True)
                .order_by("pk")
                .values_list("pk", flat=True)
            )
        else:
            team_ids = sorted(ids)
        with (
            team_state_change(team_ids, using=using),
            relation_write(manager.through, using, ids),
        ):
            parent = _post_actions.get()
            queue = [] if parent is None else parent
            start = len(queue)
            token = _post_actions.set(queue)
            try:
                yield
                if parent is None:
                    while queue:
                        _run_post(*queue.pop(0))
            except BaseException:
                del queue[start:]
                raise
            finally:
                _post_actions.reset(token)


def dispatch_roster_change(
    sender: type[models.Model],
    instance: models.Model,
    action: str,
    pk_set: set[int] | None,
    reverse: bool = False,
    using: str = "default",
    **kwargs: object,
) -> None:
    if sender is not _team_model().members.through:
        return
    signals = _tournament_signals()
    tenure = _tenure_handler()
    if action.startswith("pre_"):
        signals.handle_team_member_removal(
            sender, instance, action, pk_set, reverse=reverse, using=using
        )
        if tenure is not None:
            tenure(sender, instance, action, pk_set, reverse=reverse, using=using)
    else:
        changed = set(pk_set or ())
        if action == "post_clear":
            stash = "_teams_before_clear" if reverse else "_members_before_clear"
            changed = set(instance.__dict__.pop(stash, ()))
            instance.__dict__.pop("_chat_tenure_before_clear", None)
            action = "post_remove"
        queue = _post_actions.get()
        if queue is None:
            raise RuntimeError("Roster signals require a recorded related manager.")
        queue.append((sender, instance, action, changed, reverse, using))


def invalidate_roster_cache(
    sender: type[models.Model],
    instance: models.Model,
    action: str,
    pk_set: set[int] | None,
    reverse: bool = False,
    using: str = "default",
    **kwargs: object,
) -> None:
    # cacheops skips m2m_changed for explicit through models.
    if action not in ("pre_clear", "post_add", "pre_remove"):
        return
    owner = sender.owner_column
    other = next(
        field.attname
        for field in sender._meta.concrete_fields
        if field.is_relation and field.attname != owner
    )
    instance_column, model_column = (other, owner) if reverse else (owner, other)
    if action == "pre_clear":
        for row in (
            sender.objects.using(using)
            .nocache()
            .filter(**{instance_column: instance.pk})
        ):
            invalidate_obj(row, using=using)
        return
    for pk in pk_set or ():
        invalidate_dict(
            sender, {instance_column: instance.pk, model_column: pk}, using=using
        )


def _run_post(
    sender: type[models.Model],
    instance: models.Model,
    action: str,
    changed: set[int],
    reverse: bool,
    using: str,
) -> None:
    Team = _team_model()
    current = (
        instance
        if reverse
        else Team.objects.using(using).nocache().filter(pk=instance.pk).first()
    )
    emptied = False
    if action == "post_remove" and current is not None:
        if reverse:
            removed = changed - set(
                Team.members.through.objects.using(using)
                .nocache()
                .filter(customuser_id=instance.pk, team_id__in=changed)
                .values_list("team_id", flat=True)
            )
        else:
            removed = changed - set(
                current.members.using(using).nocache().values_list("pk", flat=True)
            )
        if removed:
            _tournament_signals().handle_team_member_removal(
                sender, current, action, removed, reverse=reverse, using=using
            )
            emptied = not reverse and current.pk is None
    tenure = _tenure_handler()
    if tenure is not None:
        tenure(sender, instance, action, changed, reverse=reverse, using=using)
    if emptied:
        instance.pk = None


@contextmanager
def team_roster_deletion(team_ids: Collection[int], using: str) -> Iterator[None]:
    Team = _team_model()
    with team_state_change(team_ids, using=using), ExitStack() as stack:
        for field in ("members", "dropin_members", "left_members", "league_users"):
            stack.enter_context(
                relation_write(
                    Team._meta.get_field(field).remote_field.through, using, team_ids
                )
            )
        yield
