from collections.abc import Iterable
from typing import Any

from django.core.exceptions import ValidationError
from django.db import models


class ImmutableHistoryError(ValidationError):
    pass


class ImmutableQuerySet(models.QuerySet):
    def update(self, **kwargs: Any) -> int:
        raise ImmutableHistoryError("Historical records cannot be updated.")

    def bulk_update(
        self,
        objs: Iterable[models.Model],
        fields: Iterable[str],
        batch_size: int | None = None,
    ) -> int:
        raise ImmutableHistoryError("Historical records cannot be updated.")

    def delete(self) -> tuple[int, dict[str, int]]:
        raise ImmutableHistoryError("Historical records cannot be deleted.")

    def _raw_delete(self, using: str) -> int:
        raise ImmutableHistoryError("Historical records cannot be deleted.")

    def bulk_create(
        self, objs: Iterable[models.Model], **kwargs: Any
    ) -> list[models.Model]:
        if kwargs.get("update_conflicts") or kwargs.get("ignore_conflicts"):
            raise ImmutableHistoryError(
                "Historical records cannot be replaced or ignored."
            )
        rows = list(objs)
        for row in rows:
            row.clean()
        return super().bulk_create(rows, **kwargs)


class ImmutableModel(models.Model):
    objects = ImmutableQuerySet.as_manager()

    class Meta:
        abstract = True
        base_manager_name = "objects"
        default_manager_name = "objects"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if (
            not self._state.adding
            or kwargs.get("force_update")
            or kwargs.get("update_fields")
        ):
            raise ImmutableHistoryError("Historical records cannot be updated.")
        self.clean()
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ImmutableHistoryError("Historical records cannot be deleted.")
