from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F

from app.models import CustomUser
from org.models import Organization, OrgApiConnection
from org.permissions import has_org_admin_access
from surveys.models import EventSurvey, SurveyRevision, SurveyTemplate
from surveys.schemas import Audience, QuestionnaireBody, SurveyDestination, SurveyTiming
from surveys.types import SurveyConflict


def publication_body(
    body: QuestionnaireBody, previous: dict | None, semantic_change_ids: set[UUID]
) -> dict:
    data = body.model_dump(mode="json")
    known = {q.id for q in body.questions} | {
        o.id for q in body.questions for o in q.options
    }
    if not semantic_change_ids <= known:
        raise ValueError("unknown_semantic_change_id")
    old_questions = {q["id"]: q for q in (previous or {}).get("questions", [])}
    for question in data["questions"]:
        old = old_questions.get(question["id"])
        incompatible = old is not None and (
            old["type"] != question["type"]
            or {o["id"] for o in old["options"]}
            != {o["id"] for o in question["options"]}
        )
        if incompatible or UUID(question["id"]) in semantic_change_ids:
            question["id"] = str(uuid4())
        for option in question["options"]:
            if incompatible or UUID(option["id"]) in semantic_change_ids:
                option["id"] = str(uuid4())
    return QuestionnaireBody.model_validate(data).model_dump(mode="json")


@transaction.atomic
def publish_template(
    *,
    organization_id: int,
    actor: CustomUser,
    body: QuestionnaireBody,
    audience: Audience,
    timing: SurveyTiming,
    template_id: UUID | None = None,
    semantic_change_ids: set[UUID] | None = None,
    export_binding: tuple[OrgApiConnection | None, SurveyDestination | None]
    | None = None,
) -> SurveyTemplate:
    if audience not in {"attendees", "staff", "both"}:
        raise ValueError("invalid_audience")
    timing = SurveyTiming.model_validate(timing.model_dump())
    if template_id is None:
        organization = Organization.objects.get(pk=organization_id)
        if not has_org_admin_access(actor, organization):
            raise PermissionDenied
        template = SurveyTemplate.objects.create(
            organization=organization, audience=audience, timing=timing.model_dump()
        )
    else:
        if (
            SurveyTemplate.objects.filter(
                pk=template_id, organization_id=organization_id, archived=False
            ).update(version=F("version") + 1)
            != 1
        ):
            raise SurveyConflict("template_changed")
        template = SurveyTemplate.objects.select_related(
            "organization", "current_revision"
        ).get(pk=template_id)
        if not has_org_admin_access(actor, template.organization):
            raise PermissionDenied
    previous = template.current_revision.body if template.current_revision_id else None
    revision = SurveyRevision.objects.create(
        template=template,
        body=publication_body(body, previous, semantic_change_ids or set()),
    )
    template.current_revision = revision
    template.audience = audience
    template.timing = timing.model_dump()
    if export_binding is not None:
        template.export_connection, destination = export_binding
        template.export_destination = (
            destination.model_dump(mode="json") if destination is not None else {}
        )
    template.save()
    return template


@transaction.atomic
def publish_event_revision(
    *,
    survey_id: UUID,
    actor: CustomUser,
    body: QuestionnaireBody,
    expected_revision: UUID,
    semantic_change_ids: set[UUID] | None = None,
) -> EventSurvey:
    # The first write fences simultaneous submit, lifecycle and publication on SQLite.
    updated = (
        EventSurvey.objects.filter(pk=survey_id, current_revision_id=expected_revision)
        .exclude(state__in=["closed", "cancelled"])
        .update(state_version=F("state_version") + 1)
    )
    if updated != 1:
        raise SurveyConflict("revision_changed")
    survey = EventSurvey.objects.select_related("organization", "current_revision").get(
        pk=survey_id
    )
    if not has_org_admin_access(actor, survey.organization):
        raise PermissionDenied
    revision = SurveyRevision.objects.create(
        survey=survey,
        body=publication_body(
            body, survey.current_revision.body, semantic_change_ids or set()
        ),
    )
    survey.current_revision = revision
    survey.save(update_fields=["current_revision"])
    return survey
