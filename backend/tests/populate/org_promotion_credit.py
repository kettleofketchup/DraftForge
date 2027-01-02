"""Populate/reset only the promotion credit browser scope; no transport is enabled."""

from collections import defaultdict
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.db import models, transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_model, invalidate_obj
from events.constants import EventState
from events.models import Event
from org.features import FeatureKey, set_org_feature
from org.models import (
    ContributionEntry,
    ContributionPointValue,
    Organization,
    OrgApiConnection,
    OrgUser,
)
from org.models_promotion_policy import PromotionCreditPolicy
from org.models_promotion_sync import ExternalPromotionReceipt
from tests.data.org_promotion_credit import (
    CREDIT_CONTROL_ORG,
    CREDIT_EVENT_NAME,
    CREDIT_GUILD_ID,
    CREDIT_ORG,
    CREDIT_ROLE_USERS,
)
from tests.populate.org_api_connections import (
    clear_action_budgets,
    reset_connection_rows,
)
from tests.populate.utils import ensure_org_user, without_task_publishing
from user.models import PositionsModel


def reset_org_promotion_credit_data() -> dict[str, Any]:
    with without_task_publishing(), transaction.atomic():
        users: dict[str, CustomUser] = {}
        for role, data in CREDIT_ROLE_USERS.items():
            user = CustomUser.objects.filter(pk=data.pk).first()
            if user is None:
                user = CustomUser(pk=data.pk, positions=PositionsModel.objects.create())
                user.set_unusable_password()
            user.username = data.username
            user.nickname = data.nickname
            user.discordId = data.discord_id
            user.is_active = True
            user.is_staff = False
            user.is_superuser = False
            user.save()
            users[role] = user
        org, _ = Organization.objects.update_or_create(
            pk=CREDIT_ORG.pk,
            defaults={
                "name": CREDIT_ORG.name,
                "timezone": CREDIT_ORG.timezone,
                "owner": users["admin"],
                "discord_server_id": CREDIT_GUILD_ID,
            },
        )
        Organization.objects.get_or_create(
            pk=CREDIT_CONTROL_ORG.pk,
            defaults={
                "name": CREDIT_CONTROL_ORG.name,
                "timezone": CREDIT_CONTROL_ORG.timezone,
            },
        )
        ContributionEntry.objects.nocache().filter(organization=org).delete()
        reset_connection_rows([org.pk])
        PromotionCreditPolicy.objects.filter(organization=org).delete()
        org.admins.set([users["admin"]])
        org.staff.clear()
        org.promoters.set([users["promoter"]])
        members = [users[role] for role in ("admin", "promoter", "target")]
        OrgUser.objects.nocache().filter(organization=org).exclude(
            user__in=members
        ).delete()
        for user in members:
            ensure_org_user(user, org)
        for key in (FeatureKey.PROMOTION, FeatureKey.CONTRIBUTIONS):
            set_org_feature(org, key, enabled=True, actor=None)
        ContributionPointValue.objects.update_or_create(
            organization=org, kind="promo_message", defaults={"points": 7}
        )
        start = timezone.now() + timedelta(days=3)
        event, _ = Event.objects.update_or_create(
            organization=org,
            name=CREDIT_EVENT_NAME,
            defaults={
                "scheduled_at": start,
                "ends_at": start + timedelta(hours=3),
                "state": EventState.UPCOMING,
                "created_by": users["admin"],
                "discord_announcement": False,
                "discord_mark_interested": False,
            },
        )
        connection = OrgApiConnection.objects.create(
            organization=org,
            name="Inbound promotion credit",
            created_by=users["admin"],
            updated_by=users["admin"],
            enabled=True,
            inbound_enabled=True,
            operations=["promotion:import"],
        )
        invalidate_model(OrgUser)
        invalidate_obj(org)
        for user in users.values():
            invalidate_obj(user)
    clear_action_budgets([org.pk], [user.pk for user in users.values()])
    return {
        "feature": "org_promotion_credit",
        "org": {"pk": org.pk, "name": org.name},
        "control": {"pk": CREDIT_CONTROL_ORG.pk, "name": CREDIT_CONTROL_ORG.name},
        "users": {
            role: {"pk": user.pk, "discord_id": user.discordId}
            for role, user in users.items()
        },
        "connection_id": connection.pk,
        "event_id": event.pk,
        "guild_id": CREDIT_GUILD_ID,
    }


def populate_org_promotion_credit_data(force: bool = False) -> None:
    reset_org_promotion_credit_data()


def org_promotion_credit_state() -> dict[str, Any]:
    entries = list(
        ContributionEntry.objects.nocache()
        .filter(organization_id=CREDIT_ORG.pk)
        .order_by("pk")
        .values(
            "id",
            "kind",
            "points",
            "event_id",
            "occurred_at",
            "reversal_of_id",
            "voided",
        )
    )
    months: defaultdict[str, int] = defaultdict(int)
    for entry in entries:
        month = (
            entry["occurred_at"]
            .astimezone(ZoneInfo(CREDIT_ORG.timezone))
            .strftime("%Y-%m")
        )
        months[month] += entry["points"]
        entry["occurred_at"] = entry["occurred_at"].isoformat()
    return {
        "entries": entries,
        "receipts": list(
            ExternalPromotionReceipt.objects.filter(organization_id=CREDIT_ORG.pk)
            .order_by("source_contact_id")
            .values("source_contact_id", "point_status", "event_id")
        ),
        "total": sum(entry["points"] for entry in entries),
        "months": dict(months),
    }


def age_org_promotion_credit_imports() -> None:
    # Plain QuerySet.update bypasses the frozen first_imported_at guard, past RETRACT_GRACE.
    models.QuerySet.update(
        ExternalPromotionReceipt.objects.filter(organization_id=CREDIT_ORG.pk),
        first_imported_at=timezone.now() - timedelta(minutes=30),
    )
