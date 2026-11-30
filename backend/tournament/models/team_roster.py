from __future__ import annotations

from collections.abc import Iterable
from typing import Any, ClassVar

from django.conf import settings
from django.db import models, router

from tournament.services.team_state_relations import require_relation_write


class RosterQuerySet(models.QuerySet):
    def _authorize(self) -> None:
        ids = set(self.nocache().values_list(self.model.owner_column, flat=True))
        require_relation_write(self.model, self.db, ids)

    def update(self, **kwargs: Any) -> int:
        self._authorize()
        return super().update(**kwargs)

    def delete(self) -> tuple[int, dict[str, int]]:
        self._authorize()
        return super().delete()

    def _raw_delete(self, using: str) -> int:
        self._authorize()
        return super()._raw_delete(using)

    def bulk_create(
        self, objs: Iterable[models.Model], **kwargs: Any
    ) -> list[models.Model]:
        objs = list(objs)
        require_relation_write(
            self.model, self.db, {getattr(obj, self.model.owner_column) for obj in objs}
        )
        return super().bulk_create(objs, **kwargs)

    def bulk_update(
        self,
        objs: Iterable[models.Model],
        fields: list[str],
        batch_size: int | None = None,
    ) -> int:
        objs = list(objs)
        require_relation_write(
            self.model, self.db, {getattr(obj, self.model.owner_column) for obj in objs}
        )
        return super().bulk_update(objs, fields, batch_size=batch_size)


class RecordedRoster(models.Model):
    owner_column: ClassVar[str] = "team_id"
    id = models.AutoField(primary_key=True)
    objects = RosterQuerySet.as_manager()

    class Meta:
        abstract = True
        base_manager_name = "objects"
        default_manager_name = "objects"

    def save(self, *args: Any, **kwargs: Any) -> None:
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        require_relation_write(type(self), using, {getattr(self, self.owner_column)})
        super().save(*args, **kwargs)

    def delete(
        self, using: str | None = None, keep_parents: bool = False
    ) -> tuple[int, dict[str, int]]:
        using = using or router.db_for_write(type(self), instance=self)
        require_relation_write(type(self), using, {getattr(self, self.owner_column)})
        return super().delete(using=using, keep_parents=keep_parents)


class TeamMember(RecordedRoster):
    team = models.ForeignKey("tournament.Team", on_delete=models.CASCADE)
    customuser = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta(RecordedRoster.Meta):
        db_table = "app_team_members"
        unique_together = (("team", "customuser"),)


class TeamDropinMember(RecordedRoster):
    team = models.ForeignKey("tournament.Team", on_delete=models.CASCADE)
    customuser = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta(RecordedRoster.Meta):
        db_table = "app_team_dropin_members"
        unique_together = (("team", "customuser"),)


class TeamLeftMember(RecordedRoster):
    team = models.ForeignKey("tournament.Team", on_delete=models.CASCADE)
    customuser = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta(RecordedRoster.Meta):
        db_table = "app_team_left_members"
        unique_together = (("team", "customuser"),)


class TeamLeagueUser(RecordedRoster):
    team = models.ForeignKey("tournament.Team", on_delete=models.CASCADE)
    leagueuser = models.ForeignKey("league.LeagueUser", on_delete=models.CASCADE)

    class Meta(RecordedRoster.Meta):
        db_table = "app_team_league_users"
        unique_together = (("team", "leagueuser"),)
