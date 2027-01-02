from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from common.utils import isTestEnvironment
from events.constants import EventState
from events.models import Event
from events.reopen import reopen_event
from league.models import League
from org.conduct.constants import Outcome, OutcomeSource
from org.conduct.finalize import finalize_event_outcomes
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import Organization, OrgApiConnection
from org.models_conduct import AttendanceOutcome
from surveys.models import (
    EventSurvey,
    SurveyDraft,
    SurveyExport,
    SurveyInvitation,
    SurveyResponse,
    SurveyRevision,
    SurveyTemplate,
)
from surveys.schemas import QuestionnaireBody, SurveyTiming
from surveys.services.lifecycle import reconcile_event
from surveys.services.templates import publish_template
from tests.data.surveys import ORG_PK_BASE, ROLES, SCENARIOS, questionnaire
from tests.populate.utils import ensure_org_user


def _guard(scenario: str) -> int:
    if not isTestEnvironment():
        raise ValueError("test_environment_required")
    if scenario not in SCENARIOS:
        raise ValueError("unknown_survey_scenario")
    return SCENARIOS.index(scenario)


def _clear(org: Organization) -> None:
    surveys = EventSurvey.objects.filter(organization=org)
    SurveyExport.objects.filter(response__survey__in=surveys).delete()
    SurveyResponse.objects.filter(survey__in=surveys).delete()
    SurveyDraft.objects.filter(invitation__survey__in=surveys).delete()
    SurveyInvitation.objects.filter(survey__in=surveys).delete()
    surveys.update(current_revision=None)
    templates = SurveyTemplate.objects.filter(organization=org)
    templates.update(current_revision=None)
    SurveyRevision.objects.filter(survey__in=surveys).delete()
    surveys.delete()
    Event.objects.filter(organization=org).delete()
    SurveyRevision.objects.filter(template__in=templates).delete()
    templates.delete()


def _fixture_org(pk: int, name: str, owner: CustomUser) -> Organization:
    if Organization.objects.filter(pk=pk).exclude(name=name).exists():
        raise ValueError("survey_fixture_org_collision")
    org, _ = Organization.objects.update_or_create(
        pk=pk, defaults={"name": name, "owner": owner}
    )
    return org


@transaction.atomic
def reset_survey_scenario(scenario: str, *, force: bool = True) -> dict[str, Any]:
    index = _guard(scenario)
    users: dict[str, CustomUser] = {}
    for offset, role in enumerate(ROLES):
        if (
            CustomUser.objects.filter(pk=12000 + index * 10 + offset)
            .exclude(username=f"survey_{scenario}_{role}")
            .exists()
        ):
            raise ValueError("survey_fixture_user_collision")
        user, _ = CustomUser.objects.update_or_create(
            pk=12000 + index * 10 + offset,
            defaults={
                "username": f"survey_{scenario}_{role}",
                "discordId": None,
                "is_staff": False,
                "is_superuser": False,
                "is_active": True,
            },
        )
        user.set_unusable_password()
        user.save(update_fields=["password"])
        users[role] = user
    org = _fixture_org(
        ORG_PK_BASE + index * 2, f"Survey Fixture {scenario}", users["admin"]
    )
    _fixture_org(
        ORG_PK_BASE + index * 2 + 1,
        f"Survey Fixture Away {scenario}",
        users["outsider"],
    )
    org.discord_server_id = ""
    org.save(update_fields=["discord_server_id"])
    org.admins.set([users["admin"]])
    org.staff.set([users["staff"]])
    invalidate_obj(org)
    League.objects.get_or_create(
        steam_league_id=18100 + index,
        defaults={"name": f"Survey Fixture League {scenario}", "organization": org},
    )
    if force:
        _clear(org)
    event = Event.objects.filter(organization=org).first()
    if event is None:
        now = timezone.now()
        staff_only = scenario == "staff"
        set_org_feature(
            org, FeatureKey.CONDUCT, enabled=not staff_only, actor=users["admin"]
        )
        event = Event.objects.create(
            name=f"Survey Fixture Event {scenario}",
            organization=org,
            created_by=users["admin"],
            host=users["host"],
            scheduled_at=now - timedelta(hours=3),
            ends_at=now - timedelta(hours=1),
            state=EventState.COMPLETED,
            conduct_finalized_at=now
            if scenario not in {"waiting", "management"} and not staff_only
            else None,
            discord_announcement=False,
            discord_mark_interested=False,
        )
        event.helpers.add(
            users["helper"], users["attendee"] if not staff_only else users["host"]
        )
        for role in ("host", "helper", "attendee", "no_show", "staff", "admin"):
            member = ensure_org_user(users[role], org)
            if role in ("attendee", "helper", "no_show") and not staff_only:
                AttendanceOutcome.objects.create(
                    organization=org,
                    event=event,
                    org_user=member,
                    event_name=event.name,
                    event_starts_at=event.scheduled_at,
                    outcome=Outcome.NO_SHOW if role == "no_show" else Outcome.ATTENDED,
                    source=OutcomeSource.STAFF,
                    reason="Synthetic offline attendance fixture",
                    finalized_at=now
                    if scenario not in {"waiting", "management"}
                    else None,
                )
        template = publish_template(
            organization_id=org.pk,
            actor=users["admin"],
            body=QuestionnaireBody.model_validate(questionnaire()),
            audience="staff"
            if staff_only
            else "both"
            if scenario == "lifecycle"
            else "attendees",
            timing=SurveyTiming(),
        )
        template.enabled = template.default_selected = True
        connection, _ = OrgApiConnection.objects.update_or_create(
            organization=org,
            name="Offline unavailable receiver",
            defaults={
                "outbound_base_url": "https://survey-receiver.invalid",
                "enabled": False,
                "survey_push_enabled": False,
                "survey_push_config": {
                    "path": "/api/organizations/{org_id}/surveys/",
                    "remote_organization_id": "1",
                },
                "outbound_auth": "none",
                "outbound_credential_ciphertext": "",
                "outbound_credential_key_id": "",
            },
        )
        template.export_connection = connection
        template.export_destination = {
            "origin": "https://survey-receiver.invalid:443",
            "path": "/api/organizations/1/surveys/",
            "remote_organization_id": "1",
        }
        template.save()
        reconcile_event(event_id=event.pk, now=now)
    return survey_scenario_data(scenario)


def survey_scenario_data(scenario: str) -> dict[str, Any]:
    index = _guard(scenario)
    users = {
        role: CustomUser.objects.get(pk=12000 + index * 10 + offset)
        for offset, role in enumerate(ROLES)
    }
    org = Organization.objects.get(
        pk=ORG_PK_BASE + index * 2,
        name=f"Survey Fixture {scenario}",
        owner=users["admin"],
    )
    other = Organization.objects.get(
        pk=ORG_PK_BASE + index * 2 + 1,
        name=f"Survey Fixture Away {scenario}",
        owner=users["outsider"],
    )
    event = Event.objects.nocache().get(organization=org)
    survey = (
        EventSurvey.objects.filter(event=event)
        .order_by("-selection_active", "pk")
        .first()
    )
    if survey is None:
        raise ValueError("survey_fixture_missing")
    invitations = {
        role: str(inv.pk)
        for role, user in users.items()
        if (inv := SurveyInvitation.objects.filter(survey=survey, user=user).first())
    }
    if scenario == "blocked":
        SurveyInvitation.objects.filter(survey=survey).update(invitation_state="failed")
    return {
        "org_id": org.pk,
        "org_name": org.name,
        "other_org_id": other.pk,
        "event_id": event.pk,
        "survey_id": str(survey.pk),
        "template_id": str(survey.template_id),
        "revision_id": str(survey.current_revision_id),
        "question_id": survey.current_revision.body["questions"][0]["id"],
        "questionnaire": survey.current_revision.body,
        "users": {role: user.pk for role, user in users.items()},
        "invitations": invitations,
        "state": survey.state,
    }


@transaction.atomic
def advance_survey_scenario(scenario: str, action: str) -> dict[str, Any]:
    _guard(scenario)
    if scenario not in {"waiting", "management", "lifecycle"} or action not in {
        "finalize",
        "reopen",
        "prepare-resume",
    }:
        raise ValueError("unknown_survey_action")
    data = survey_scenario_data(scenario)
    event = Event.objects.nocache().get(pk=data["event_id"])
    if action == "finalize":
        finalize_event_outcomes(event, now=timezone.now(), actor=event.created_by)
    elif action == "reopen":
        if not reopen_event(event, actor=event.created_by).reopened:
            raise ValueError("event_not_closed")
    elif event.state == EventState.SIGNUPS_OPEN:
        Event.objects.filter(pk=event.pk).update(state=EventState.IN_PROGRESS)
        invalidate_obj(event)
    else:
        raise ValueError("event_not_reopened")
    return survey_scenario_data(scenario)


def populate_surveys_data(force: bool = False) -> None:
    _guard(SCENARIOS[0])
    for scenario in SCENARIOS:
        reset_survey_scenario(scenario, force=force)
