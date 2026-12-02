from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIRequestFactory

from app.models import CustomUser
from org.models import (
    ContributionEntry,
    Organization,
    OrgApiConnection,
    OrgApiPromotionAdoption,
    OrgUser,
)
from org.models_promotion_policy import PromotionCreditPolicy
from tests.data.org_promotion_credit import CREDIT_ORG, CREDIT_ROLE_USERS
from tests.populate.org_promotion_credit import (
    org_promotion_credit_state,
    populate_org_promotion_credit_data,
    reset_org_promotion_credit_data,
)
from tests.populate.team_history import DEPARTED_PKS, populate_team_history_data
from tests.test_org_promotion_credit import reset_org_promotion_credit


class OrgPromotionCreditFixtureTests(TestCase):
    def test_populate_and_reset_are_idempotent_and_isolated(self) -> None:
        control = Organization.objects.create(name="Synthetic untouched control")
        with patch("discordbot.services.discord_members.requests.get") as network:
            populate_org_promotion_credit_data()
            first = reset_org_promotion_credit_data()
            counts = (
                Organization.objects.count(),
                CustomUser.objects.count(),
                OrgUser.objects.count(),
            )
            connection = OrgApiConnection.objects.get(pk=first["connection_id"])
            self.assertTrue(connection.inbound_enabled)
            self.assertEqual(connection.operations, ["promotion:import"])
            self.assertFalse(connection.promotion_push_enabled)
            self.assertFalse(connection.outbound_base_url)
            self.assertFalse(
                OrgApiPromotionAdoption.objects.filter(
                    organization_id=first["org"]["pk"]
                ).exists()
            )
            self.assertFalse(
                OrgUser.objects.filter(
                    organization_id=first["org"]["pk"],
                    user_id=first["users"]["outsider"]["pk"],
                ).exists()
            )

            Organization.objects.filter(pk=first["control"]["pk"]).update(
                description="keep control"
            )
            org = Organization.objects.get(pk=first["org"]["pk"])
            PromotionCreditPolicy.objects.create(
                organization=org, credit_mode="organization"
            )
            ContributionEntry.objects.create(
                organization=org,
                org_user=OrgUser.objects.get(
                    organization=org, user_id=first["users"]["promoter"]["pk"]
                ),
                kind="manual",
                points=3,
                occurred_at=timezone.now(),
            )
            populate_org_promotion_credit_data(force=True)
            again = reset_org_promotion_credit_data()

            self.assertEqual(again["org"], first["org"])
            self.assertEqual(again["users"], first["users"])
            self.assertEqual(again["event_id"], first["event_id"])
            self.assertEqual(
                counts,
                (
                    Organization.objects.count(),
                    CustomUser.objects.count(),
                    OrgUser.objects.count(),
                ),
            )
            self.assertEqual(
                OrgApiConnection.objects.filter(organization_id=CREDIT_ORG.pk).count(),
                1,
            )
            control.refresh_from_db()
            self.assertEqual(control.name, "Synthetic untouched control")
            self.assertEqual(
                Organization.objects.get(pk=first["control"]["pk"]).description,
                "keep control",
            )
            self.assertFalse(
                PromotionCreditPolicy.objects.filter(organization=org).exists()
            )
            self.assertEqual(
                org_promotion_credit_state(),
                {"entries": [], "receipts": [], "total": 0, "months": {}},
            )
            self.assertFalse(
                ContributionEntry.objects.filter(organization=control).exists()
            )
            network.assert_not_called()

    def test_users_survive_team_history_populate(self) -> None:
        credit_pks = {user.pk for user in CREDIT_ROLE_USERS.values()}
        self.assertFalse(credit_pks & set(DEPARTED_PKS))
        with patch("discordbot.services.discord_members.requests.get"):
            populate_org_promotion_credit_data()
            populate_team_history_data(force=True)
            populate_team_history_data(force=True)
        for role, user in CREDIT_ROLE_USERS.items():
            stored = CustomUser.objects.get(pk=user.pk)
            self.assertEqual(stored.username, user.username)
            member = OrgUser.objects.filter(
                organization_id=CREDIT_ORG.pk, user_id=user.pk
            ).exists()
            self.assertEqual(member, role != "outsider", role)

    @override_settings(TEST=False)
    def test_reset_is_unavailable_outside_test_mode(self) -> None:
        response = reset_org_promotion_credit(
            APIRequestFactory().post("/", {}, format="json")
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Organization.objects.filter(pk=CREDIT_ORG.pk).exists())
