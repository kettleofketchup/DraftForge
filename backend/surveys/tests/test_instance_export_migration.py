from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from surveys.models import EventSurvey, SurveyTemplate


class InstanceExportMigrationTests(TransactionTestCase):
    def test_existing_instances_snapshot_current_template_binding(self) -> None:
        executor = MigrationExecutor(connection)
        latest = executor.loader.graph.leaf_nodes()
        previous = [("surveys", "0002_eventsurvey_last_reconciled_at")]
        executor.migrate(previous)
        try:
            targets = [target for target in latest if target[0] != "surveys"] + previous
            apps = executor.loader.project_state(targets).apps
            organization = apps.get_model("org", "Organization").objects.create(
                name="Migration org"
            )
            receiver = apps.get_model("org", "OrgApiConnection").objects.create(
                organization_id=organization.pk,
                name="Migration receiver",
                outbound_base_url="https://receiver.example",
            )
            destination = {
                "origin": "https://receiver.example:443",
                "path": "/api/organizations/42/surveys/",
                "remote_organization_id": "42",
            }
            template_model = apps.get_model("surveys", "SurveyTemplate")
            survey_model = apps.get_model("surveys", "EventSurvey")
            bound = template_model.objects.create(
                organization_id=organization.pk,
                export_connection_id=receiver.pk,
                export_destination=destination,
            )
            unbound = template_model.objects.create(organization_id=organization.pk)
            bound_survey = survey_model.objects.create(
                organization_id=organization.pk, template_id=bound.pk
            )
            unbound_survey = survey_model.objects.create(
                organization_id=organization.pk, template_id=unbound.pk
            )
        finally:
            MigrationExecutor(connection).migrate(latest)

        migrated = EventSurvey.objects.get(pk=bound_survey.pk)
        self.assertEqual(migrated.export_connection_id, receiver.pk)
        self.assertEqual(migrated.export_destination, destination)
        migrated = EventSurvey.objects.get(pk=unbound_survey.pk)
        self.assertIsNone(migrated.export_connection_id)
        self.assertEqual(migrated.export_destination, {})
        SurveyTemplate.objects.filter(pk=bound.pk).update(
            export_connection=None, export_destination={}
        )
        migrated = EventSurvey.objects.get(pk=bound_survey.pk)
        self.assertEqual(migrated.export_connection_id, receiver.pk)
        self.assertEqual(migrated.export_destination, destination)
