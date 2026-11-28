from typing import Any

from django.db import models
from django.db.models.fields.related_descriptors import ManyToManyDescriptor
from django.utils.functional import cached_property

from tournament.services.team_state_relations import roster_operation


class RecordedRosterDescriptor(ManyToManyDescriptor):
    @cached_property
    def related_manager_cls(self) -> type:
        base = super().related_manager_cls

        class RecordedManager(base):
            def add(self, *objs: Any, through_defaults: dict | None = None) -> None:
                with roster_operation(self, objs, "add"):
                    super().add(*objs, through_defaults=through_defaults)

            def remove(self, *objs: Any) -> None:
                with roster_operation(self, objs, "remove"):
                    super().remove(*objs)

            def clear(self) -> None:
                with roster_operation(self, (), "clear"):
                    super().clear()

            def set(
                self,
                objs: Any,
                *,
                clear: bool = False,
                through_defaults: dict | None = None,
            ) -> None:
                objs = tuple(objs)
                with roster_operation(self, objs, "clear" if clear else "set"):
                    super().set(objs, clear=clear, through_defaults=through_defaults)

        return RecordedManager


class RecordedRosterManyToManyField(models.ManyToManyField):
    def contribute_to_class(
        self, cls: type[models.Model], name: str, **kwargs: Any
    ) -> None:
        super().contribute_to_class(cls, name, **kwargs)
        setattr(
            cls, self.name, RecordedRosterDescriptor(self.remote_field, reverse=False)
        )

    def contribute_to_related_class(
        self, cls: type[models.Model], related: Any
    ) -> None:
        super().contribute_to_related_class(cls, related)
        if not self.remote_field.hidden and not related.related_model._meta.swapped:
            setattr(
                cls,
                related.accessor_name,
                RecordedRosterDescriptor(self.remote_field, reverse=True),
            )
