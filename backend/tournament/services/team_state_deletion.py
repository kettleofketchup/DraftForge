from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib import import_module
from itertools import groupby
from threading import get_ident
from typing import Any

from django.apps import apps
from django.db import connections, models, router, transaction
from django.db.models import Q
from django.db.models.deletion import Collector


@dataclass(frozen=True)
class DeletionScope:
    using: str
    connection: object
    thread_id: int = field(default_factory=get_ident)
    ids: dict[str, frozenset[int]] = field(default_factory=dict)


_scopes: ContextVar[tuple[DeletionScope, ...]] = ContextVar(
    "team_state_deletion_scopes", default=()
)

GUARDED_LABELS: tuple[str, ...] = ("app.CustomUser", "league.LeagueUser")
ROSTER_FIELDS: tuple[str, ...] = (
    "members",
    "dropin_members",
    "left_members",
    "league_users",
)


# app/league/org models import this module before tournament models load.
def _model(label: str) -> type[models.Model]:
    return apps.get_model(label)


def _recording() -> Any:
    return import_module("tournament.services.team_state_recording")


def _relations() -> Any:
    return import_module("tournament.services.team_state_relations")


def require_deletion_owner(
    sender: type[models.Model], instance: models.Model, using: str, **kwargs: object
) -> None:
    label = sender._meta.concrete_model._meta.label
    for scope in reversed(_scopes.get()):
        if (
            scope.using == using
            and scope.thread_id == get_ident()
            and scope.connection is connections[using]
            and instance.pk in scope.ids.get(label, frozenset())
        ):
            return
    raise RuntimeError(f"{label} deletion requires the team state deletion owner.")


def require_team_deletion_owner(
    sender: type[models.Model], instance: models.Model, using: str, **kwargs: object
) -> None:
    owner = _recording().recording_owner(using)
    if owner is None or instance.pk not in owner.before:
        raise RuntimeError("Team deletion requires the team state deletion owner.")


def deletion_collector_active(using: str) -> bool:
    return any(
        scope.using == using
        and scope.thread_id == get_ident()
        and scope.connection is connections[using]
        for scope in _scopes.get()
    )


@contextmanager
def _deletion_scope(using: str, ids: dict[str, frozenset[int]]) -> Iterator[None]:
    token = _scopes.set(
        (*_scopes.get(), DeletionScope(using, connections[using], ids=ids))
    )
    try:
        yield
    finally:
        _scopes.reset(token)


class TeamStateCollector(Collector):
    @classmethod
    def for_roots(
        cls,
        objs: Iterable[models.Model],
        *,
        using: str,
        keep_parents: bool = False,
    ) -> TeamStateCollector:
        collector = cls(using=using, origin=None)
        ordered = sorted(objs, key=lambda obj: type(obj)._meta.label)
        for _, group in groupby(ordered, key=lambda obj: type(obj)._meta.label):
            collector.collect(list(group), keep_parents=keep_parents)
        return collector

    def collected_ids(self, label: str) -> set[int]:
        model = _model(label)._meta.concrete_model
        ids = {
            obj.pk
            for collected, instances in self.data.items()
            if collected._meta.concrete_model is model
            for obj in instances
        }
        for qs in self.fast_deletes:
            if qs.model._meta.concrete_model is model:
                ids.update(qs.nocache().values_list("pk", flat=True))
        return ids

    def affected_team_ids(self) -> tuple[set[int], dict[str, frozenset[int]]]:
        Team = _model("tournament.Team")
        guarded = {
            label: frozenset(self.collected_ids(label)) for label in GUARDED_LABELS
        }
        user_ids = guarded["app.CustomUser"]
        league_user_ids = guarded["league.LeagueUser"]
        league_ids = self.collected_ids("league.League")
        org_ids = self.collected_ids("org.Organization")
        team_ids = self.collected_ids("tournament.Team")
        query = Q()
        if user_ids:
            query |= _people_q(user_ids)
        if league_user_ids:
            query |= Q(league_users__in=league_user_ids)
        if league_ids:
            query |= Q(tournament__league_id__in=league_ids)
        if org_ids:
            query |= Q(tournament__organization_id__in=org_ids)
        for org_id, people in self._org_people(user_ids).items():
            query |= _people_q(people) & (
                Q(tournament__league__organization_id=org_id)
                | Q(tournament__organization_id=org_id)
            )
        if query:
            team_ids.update(
                Team.objects.using(self.using)
                .nocache()
                .filter(query)
                .values_list("pk", flat=True)
            )
        return team_ids, guarded

    def _org_people(self, skip_user_ids: Collection[int]) -> dict[int, set[int]]:
        model = _model("org.OrgUser")._meta.concrete_model
        people: dict[int, set[int]] = {}
        for collected, instances in self.data.items():
            if collected._meta.concrete_model is not model:
                continue
            for org_user in instances:
                if org_user.user_id not in skip_user_ids:
                    people.setdefault(org_user.organization_id, set()).add(
                        org_user.user_id
                    )
        return people

    def delete(self) -> tuple[int, dict[str, int]]:
        team_ids, guarded = self.affected_team_ids()
        Team = _model("tournament.Team")
        ordered = sorted(team_ids)
        with ExitStack() as stack:
            if ordered:
                stack.enter_context(
                    _recording().team_state_change(ordered, using=self.using)
                )
            for name in ROSTER_FIELDS:
                stack.enter_context(
                    _relations().relation_write(
                        Team._meta.get_field(name).remote_field.through,
                        self.using,
                        ordered,
                    )
                )
            stack.enter_context(_deletion_scope(self.using, guarded))
            return super().delete()


def _people_q(user_ids: Collection[int]) -> Q:
    people = Q(captain_id__in=user_ids) | Q(deputy_captain_id__in=user_ids)
    for relation in ("members", "dropin_members", "left_members"):
        people |= Q(**{f"{relation}__in": user_ids})
    return people | Q(league_users__user_id__in=user_ids)


def _deletable(qs: models.QuerySet) -> models.QuerySet:
    qs._not_support_combined_queries("delete")
    if qs.query.is_sliced:
        raise TypeError("Cannot use 'limit' or 'offset' with delete().")
    if qs.query.distinct_fields:
        raise TypeError("Cannot call delete() after .distinct(*fields).")
    if qs._fields is not None:
        raise TypeError("Cannot call delete() after .values() or .values_list()")
    target = qs._chain()
    target._for_write = True
    target.query.select_for_update = False
    target.query.select_related = False
    target.query.clear_ordering(force=True)
    return target


def delete_with_team_states(
    objects: models.Model | models.QuerySet,
    *,
    using: str | None = None,
    keep_parents: bool = False,
) -> tuple[int, dict[str, int]]:
    if isinstance(objects, models.QuerySet):
        roots: models.QuerySet | list[models.Model] = _deletable(objects)
        using = using or roots.db
    else:
        if not objects._is_pk_set():
            raise ValueError(
                f"{objects._meta.object_name} object can't be deleted because its "
                f"{objects._meta.pk.attname} attribute is set to None."
            )
        roots = [objects]
        using = using or router.db_for_write(type(objects), instance=objects)
    with transaction.atomic(using=using, savepoint=False):
        collector = TeamStateCollector(using=using, origin=objects)
        collector.collect(roots, keep_parents=keep_parents)
        result = collector.delete()
    if isinstance(objects, models.QuerySet):
        objects._result_cache = None
    return result


class TeamStateDeletionQuerySet(models.QuerySet):
    def delete(self) -> tuple[int, dict[str, int]]:
        return delete_with_team_states(self, using=self.db)

    delete.alters_data = True
    delete.queryset_only = True


class TeamStateDeletionModel:
    def delete(
        self, using: str | None = None, keep_parents: bool = False
    ) -> tuple[int, dict[str, int]]:
        return delete_with_team_states(self, using=using, keep_parents=keep_parents)

    delete.alters_data = True
