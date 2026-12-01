from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps
from django.utils import timezone


MODES = [("event", "Event invitations"), ("organization", "Organization contacts")]


def backfill_policies(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    receipts = apps.get_model("org", "ExternalPromotionReceipt")
    policies = apps.get_model("org", "PromotionCreditPolicy")
    alias = schema_editor.connection.alias
    org_ids = receipts.objects.using(alias).order_by().values_list(
        "organization_id", flat=True
    ).distinct()
    policies.objects.using(alias).bulk_create(
        [policies(organization_id=org_id, credit_mode="event", revision=1) for org_id in org_ids],
        batch_size=500,
    )


class Migration(migrations.Migration):
    dependencies = [("org", "0043_orgsettings_signup_record_retention_days")]

    operations = [
        migrations.CreateModel(
            name="PromotionCreditPolicy",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("credit_mode", models.CharField(choices=MODES, default="event", max_length=16)),
                ("revision", models.PositiveIntegerField(default=1)),
                ("created_at", models.DateTimeField(default=timezone.now)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("organization", models.OneToOneField(on_delete=models.CASCADE, related_name="promotion_credit_policy", to="org.organization")),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(condition=models.Q(credit_mode__in=["event", "organization"]), name="promotion_policy_valid_mode"),
                    models.CheckConstraint(condition=models.Q(revision__gte=1), name="promotion_policy_positive_revision"),
                ],
            },
        ),
        migrations.AddField(
            model_name="orgapipromotionbinding", name="credit_mode",
            field=models.CharField(choices=MODES, default="event", max_length=16),
        ),
        migrations.AddField(
            model_name="externalpromotionreceipt", name="credit_mode",
            field=models.CharField(choices=MODES, default="event", max_length=16),
        ),
        migrations.RunPython(backfill_policies, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="orgapipromotionbinding",
            constraint=models.CheckConstraint(condition=models.Q(credit_mode__in=["event", "organization"]), name="promotion_binding_valid_mode"),
        ),
        migrations.AddConstraint(
            model_name="externalpromotionreceipt",
            constraint=models.CheckConstraint(condition=models.Q(credit_mode__in=["event", "organization"]), name="promotion_receipt_valid_mode"),
        ),
        migrations.RemoveConstraint(model_name="externalpromotionreceipt", name="uniq_external_promo_point"),
        migrations.AddConstraint(
            model_name="externalpromotionreceipt",
            constraint=models.UniqueConstraint(
                fields=["organization", "event", "discord_id"],
                condition=models.Q(holds_point=True, event__isnull=False, contact_reason="EVENT_INVITE"),
                name="uniq_external_promo_point",
            ),
        ),
        migrations.RemoveConstraint(model_name="externalpromotionreceipt", name="ck_ext_promo_rcpt_occasion_xor_date"),
        migrations.AddConstraint(
            model_name="externalpromotionreceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(occasion_id__isnull=True) | models.Q(event_date__isnull=True),
                name="ck_ext_promo_rcpt_occasion_xor_date",
            ),
        ),
        migrations.RemoveConstraint(model_name="externalpromotionreceipt", name="ck_ext_promo_rcpt_point_has_event"),
        migrations.AddConstraint(
            model_name="externalpromotionreceipt",
            constraint=models.CheckConstraint(
                condition=models.Q(holds_point=False) | models.Q(credit_mode="organization") | models.Q(event__isnull=False),
                name="ck_ext_promo_rcpt_point_has_event",
            ),
        ),
    ]
