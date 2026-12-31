from typing import cast

from django import forms
from django.contrib import admin
from django.db import transaction
from django.db.models import QuerySet
from django.http import HttpRequest

from app.models import CustomUser
from orgsites.labels import LabelError, normalize_label
from orgsites.models import OrgSiteLabel
from orgsites.services import delete_label_row


class HeldLabelForm(forms.ModelForm):
    class Meta:
        model = OrgSiteLabel
        fields = ("label", "released_at")
        help_texts = {
            "label": "Blocks this name: no organization can choose it until the "
            "row is deleted.",
        }

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        if "released_at" in self.fields:
            self.fields["released_at"].required = True

    def clean_label(self) -> str:
        try:
            return normalize_label(self.cleaned_data["label"])
        except LabelError as exc:
            raise forms.ValidationError(exc.detail) from exc


@admin.register(OrgSiteLabel)
class OrgSiteLabelAdmin(admin.ModelAdmin):
    form = HeldLabelForm
    list_display = ("label", "organization", "created_at", "released_at")
    list_filter = (("released_at", admin.EmptyFieldListFilter),)
    list_select_related = ("organization",)
    search_fields = ("label", "organization__name")

    def get_fields(
        self, request: HttpRequest, obj: OrgSiteLabel | None = None
    ) -> tuple[str, ...]:
        if obj is None:
            return ("label", "released_at")
        return ("label", "organization", "created_at", "released_at")

    def has_change_permission(
        self, request: HttpRequest, obj: OrgSiteLabel | None = None
    ) -> bool:
        return False

    def delete_model(self, request: HttpRequest, obj: OrgSiteLabel) -> None:
        delete_label_row(obj, actor=cast(CustomUser, request.user))

    def delete_queryset(
        self, request: HttpRequest, queryset: QuerySet[OrgSiteLabel]
    ) -> None:
        with transaction.atomic():
            for row in queryset:
                delete_label_row(row, actor=cast(CustomUser, request.user))
