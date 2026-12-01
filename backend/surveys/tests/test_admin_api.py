from datetime import timedelta
from typing import Any
from uuid import uuid4

from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from app.models import CustomUser
from events.models import Event
from org.models import Organization, OrgApiConnection, OrgUser
from surveys.models import EventSurveySelectionState, SurveyTemplate
from surveys.tests.test_submissions import RespondentFixture
from surveys.tests.test_templates import body_data


@override_settings(CACHEOPS_ENABLED=True)
class PermissionRevocationTests(TransactionTestCase):
    def test_cached_role_revocation_is_effective_on_next_request(self) -> None:
        owner = CustomUser.objects.create_user(username="survey-owner")
        actor = CustomUser.objects.create_user(username="survey-revoked-role")
        org = Organization.objects.create(name="Survey revocation org", owner=owner)
        event = Event.objects.create(
            name="Revocation event",
            organization=org,
            created_by=owner,
            scheduled_at=timezone.now(),
        )
        client = APIClient()
        client.force_authenticate(actor)
        for role in (org.admins, org.staff):
            role.add(actor)
            self.assertEqual(
                client.get(f"/api/surveys/events/{event.pk}/").status_code, 200
            )
            role.remove(actor)
            self.assertEqual(
                client.get(f"/api/surveys/events/{event.pk}/").status_code, 404
            )


class AdminApiTests(RespondentFixture):
    client: APIClient
    templates_url: str
    event_url: str
    base: str
    staff: CustomUser
    org_admin: CustomUser
    helper: CustomUser
    member: CustomUser
    outsider: CustomUser
    site: CustomUser

    def setUp(self) -> None:
        super().setUp()
        self.client = APIClient()
        self.templates_url = f"/api/surveys/organizations/{self.org.pk}/templates/"
        self.event_url = f"/api/surveys/events/{self.event.pk}/"
        self.base = f"/api/surveys/{self.survey.pk}/"
        self.staff = CustomUser.objects.create_user(username="results-staff")
        self.org.staff.add(self.staff)
        self.org_admin = CustomUser.objects.create_user(username="config-admin")
        self.org.admins.add(self.org_admin)
        self.helper = CustomUser.objects.create_user(username="event-helper")
        self.event.helpers.add(self.helper)
        self.member = CustomUser.objects.create_user(username="org-member")
        OrgUser.objects.create(organization=self.org, user=self.member)
        self.outsider = CustomUser.objects.create_user(username="outsider")
        self.site = CustomUser.objects.create_user(username="site-admin", is_staff=True)

    def template_body(self) -> dict[str, Any]:
        return {
            "questionnaire": body_data(),
            "audience": "staff",
            "timing": {},
            "enabled": False,
            "default_selected": False,
            "export_connection_id": None,
        }

    def test_permission_matrix(self) -> None:
        for actor, read, mutate in (
            (self.site, True, True),
            (self.admin, True, True),
            (self.org_admin, True, True),
            (self.staff, True, False),
            (self.actor, False, False),
            (self.helper, False, False),
            (self.member, False, False),
            (self.outsider, False, False),
        ):
            self.client.force_authenticate(actor)
            with self.subTest(actor=actor.username):
                for suffix in ("results/", "summary/", "deliveries/"):
                    self.assertEqual(
                        self.client.get(self.base + suffix).status_code,
                        200 if read else 404,
                    )
                self.assertEqual(
                    self.client.get(self.event_url).status_code, 200 if read else 404
                )
                self.assertEqual(
                    self.client.get(self.templates_url).status_code,
                    200 if mutate else 404,
                )
                self.assertEqual(
                    self.client.post(
                        self.templates_url, self.template_body(), format="json"
                    ).status_code,
                    201 if mutate else 404,
                )
                self.assertEqual(
                    self.client.patch(
                        self.base + "invitations/", {"enabled": False}, format="json"
                    ).status_code,
                    200 if mutate else 404,
                )
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(self.base + "results/").status_code, (401, 403))

    def test_template_versioned_publish_archive_and_future_only(self) -> None:
        self.client.force_authenticate(self.admin)
        created = self.client.post(
            self.templates_url, self.template_body(), format="json"
        )
        self.assertEqual(created.status_code, 201)
        template = created.json()
        self.assertFalse(template["enabled"])
        self.assertEqual(template["edit_scope"], "future_instances")
        url = self.templates_url + template["id"] + "/"
        body = self.template_body() | {
            "expected_version": template["version"],
            "enabled": True,
        }
        published = self.client.put(url, body, format="json")
        self.assertEqual(published.status_code, 200)
        self.assertEqual(self.client.put(url, body, format="json").status_code, 409)
        self.assertEqual(
            self.client.delete(
                url, {"expected_version": published.json()["version"]}, format="json"
            ).status_code,
            200,
        )
        self.assertTrue(SurveyTemplate.objects.get(pk=template["id"]).archived)
        self.survey.refresh_from_db()
        self.assertEqual(self.survey.current_revision_id, self.revision.pk)

    def test_active_publication_requires_expected_revision(self) -> None:
        self.client.force_authenticate(self.admin)
        payload = {
            "questionnaire": body_data(),
            "expected_revision": str(self.revision.pk),
        }
        response = self.client.post(self.base + "revision/", payload, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.json()["revision_id"], str(self.revision.pk))
        self.assertEqual(
            self.client.post(
                self.base + "revision/", payload, format="json"
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(self.base + "close/", {}, format="json").status_code, 200
        )
        self.assertEqual(
            self.client.patch(
                self.base + "invitations/", {"enabled": True}, format="json"
            ).status_code,
            409,
        )

    def test_delayed_selection_editable_until_delivery_not_cohort_freeze(self) -> None:
        self.client.force_authenticate(self.admin)
        self.survey.state = "scheduled"
        self.survey.delivery_due_at = self.now + timedelta(days=1)
        self.survey.save()
        EventSurveySelectionState.objects.filter(event=self.event).update(
            delivery_started=False
        )
        self.assertTrue(self.client.get(self.event_url).json()["selection_editable"])
        self.assertTrue(self.survey.cohort_frozen)
        self.assertEqual(
            self.client.put(
                self.event_url, {"template_ids": []}, format="json"
            ).status_code,
            200,
        )
        self.client.force_authenticate(self.actor)
        self.assertEqual(self.client.get("/api/surveys/me/").json(), [])
        self.client.force_authenticate(self.admin)
        self.assertEqual(
            self.client.put(
                self.event_url, {"template_ids": [str(self.template.pk)]}, format="json"
            ).status_code,
            200,
        )
        EventSurveySelectionState.objects.filter(event=self.event).update(
            delivery_started=True
        )
        result = self.client.get(self.event_url).json()
        self.assertFalse(result["selection_editable"])
        self.assertEqual(result["selection_lock_reason"], "delivery_started")
        self.assertEqual(
            self.client.put(
                self.event_url, {"template_ids": []}, format="json"
            ).status_code,
            409,
        )

    def test_future_defaults_do_not_relabel_locked_event_selection(self) -> None:
        self.client.force_authenticate(self.admin)
        self.template.default_selected = False
        self.template.save()
        response = self.client.get(self.event_url)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["selection_editable"])
        self.assertEqual(response.json()["template_ids"], [str(self.template.pk)])

    def test_foreign_org_and_event_assignments_never_grant_mutations(self) -> None:
        other = Organization.objects.create(
            name="Other survey org", owner=self.outsider
        )
        self.client.force_authenticate(self.admin)
        self.assertEqual(
            self.client.get(
                f"/api/surveys/organizations/{other.pk}/templates/"
            ).status_code,
            404,
        )
        for actor in (self.staff, self.actor, self.helper, self.member, self.outsider):
            self.client.force_authenticate(actor)
            for suffix, method, payload in (
                (
                    "revision/",
                    "post",
                    {
                        "questionnaire": body_data(),
                        "expected_revision": str(self.revision.pk),
                    },
                ),
                ("close/", "post", {}),
                ("invitations/", "patch", {"enabled": False}),
                (
                    f"deliveries/{uuid4()}/resume/",
                    "post",
                    {"expected_config_version": 1},
                ),
            ):
                self.assertEqual(
                    getattr(self.client, method)(
                        self.base + suffix, payload, format="json"
                    ).status_code,
                    404,
                )
            self.assertEqual(
                self.client.put(
                    self.event_url, {"template_ids": []}, format="json"
                ).status_code,
                404,
            )
            detail = self.templates_url + str(self.template.pk) + "/"
            self.assertEqual(
                self.client.put(
                    detail,
                    self.template_body() | {"expected_version": self.template.version},
                    format="json",
                ).status_code,
                404,
            )
            self.assertEqual(
                self.client.delete(
                    detail, {"expected_version": self.template.version}, format="json"
                ).status_code,
                404,
            )
        self.survey.refresh_from_db()
        self.assertEqual(self.survey.state, "open")

    def test_connection_binding_is_same_org_valid_destination_and_transactional(
        self,
    ) -> None:
        other = Organization.objects.create(
            name="Other receiver org", owner=self.outsider
        )
        foreign = OrgApiConnection.objects.create(
            organization=other,
            name="Foreign",
            outbound_base_url="https://receiver.example",
        )
        local = OrgApiConnection.objects.create(
            organization=self.org,
            name="Local",
            outbound_base_url="https://receiver.example",
        )
        invalid = OrgApiConnection.objects.create(
            organization=self.org, name="Unset receiver"
        )
        self.client.force_authenticate(self.admin)
        before = SurveyTemplate.objects.count()
        for connection in (foreign, invalid):
            response = self.client.post(
                self.templates_url,
                self.template_body() | {"export_connection_id": connection.pk},
                format="json",
            )
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json(), {"code": "survey_invalid_request"})
            self.assertEqual(SurveyTemplate.objects.count(), before)
        response = self.client.post(
            self.templates_url,
            self.template_body() | {"export_connection_id": local.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        template = SurveyTemplate.objects.get(pk=response.json()["id"])
        self.assertEqual(
            template.export_destination["origin"], "https://receiver.example:443"
        )
        self.assertEqual(
            template.export_destination["path"],
            f"/api/v1/organizations/{self.org.pk}/survey-responses",
        )
        self.assertFalse(local.survey_push_enabled)

    def test_malformed_and_foreign_resource_ids(self) -> None:
        self.client.force_authenticate(self.admin)
        EventSurveySelectionState.objects.filter(event=self.event).update(
            delivery_started=False
        )
        self.assertEqual(
            self.client.put(
                self.event_url, {"template_ids": [str(uuid4())]}, format="json"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                self.templates_url,
                self.template_body() | {"enabled": "true"},
                format="json",
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                self.base + "revision/", {"questionnaire": body_data()}, format="json"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.get(f"/api/surveys/{uuid4()}/results/").status_code, 404
        )
        self.assertEqual(
            self.client.get(self.templates_url + str(uuid4()) + "/").status_code, 404
        )
