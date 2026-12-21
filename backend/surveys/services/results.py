from collections import Counter
from uuid import UUID

from django.db.models import Count, Q
from django.http import Http404

from app.models import CustomUser
from surveys.api_schemas import (
    QuestionSummary,
    RevisionSummary,
    SurveyDeliveriesPage,
    SurveyResultsPage,
    SurveySummary,
)
from surveys.models import (
    EventSurvey,
    SurveyExport,
    SurveyInvitation,
    SurveyResponse,
    SurveyRevision,
)
from surveys.schemas import QuestionnaireBody
from surveys.serializers.admin import require_access
from surveys.serializers.results import delivery_record, response_record


def accessible_survey(
    *, survey_id: UUID, actor: CustomUser, admin: bool = False
) -> EventSurvey:
    survey = (
        EventSurvey.objects.select_related("current_revision")
        .filter(pk=survey_id)
        .first()
    )
    if survey is None:
        raise Http404
    require_access(organization_id=survey.organization_id, actor=actor, admin=admin)
    return survey


def results_for(
    *, survey_id: UUID, actor: CustomUser, cursor: UUID | None, limit: int
) -> SurveyResultsPage:
    accessible_survey(survey_id=survey_id, actor=actor)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid_limit")
    rows = (
        SurveyResponse.objects.filter(survey_id=survey_id)
        .select_related("revision")
        .order_by("pk")
    )
    if cursor is not None:
        rows = rows.filter(pk__gt=cursor)
    page = list(rows[: limit + 1])
    return SurveyResultsPage(
        responses=[response_record(row) for row in page[:limit]],
        next_cursor=page[limit - 1].pk if len(page) > limit else None,
    )


def summary_for(*, survey_id: UUID, actor: CustomUser) -> SurveySummary:
    accessible_survey(survey_id=survey_id, actor=actor)
    revisions = list(SurveyRevision.objects.filter(survey_id=survey_id).order_by("pk"))
    bodies = {row.pk: QuestionnaireBody.model_validate(row.body) for row in revisions}
    counts: Counter[UUID] = Counter()
    answered: Counter[tuple[UUID, UUID]] = Counter()
    distributions: dict[tuple[UUID, UUID], Counter[str]] = {}
    for response in (
        SurveyResponse.objects.filter(survey_id=survey_id)
        .select_related("revision")
        .only("revision_id", "answers", "revision__body")
        .iterator()
    ):
        revision_id, answers = response.revision_id, response.answers
        if revision_id not in bodies:
            bodies[revision_id] = QuestionnaireBody.model_validate(
                response.revision.body
            )
        counts[revision_id] += 1
        for question in bodies[revision_id].questions:
            key = (revision_id, question.id)
            if str(question.id) not in answers:
                continue
            answered[key] += 1
            value = answers[str(question.id)]
            distribution = distributions.setdefault(key, Counter())
            if question.type in {"single_choice", "rating"}:
                distribution[str(value)] += 1
            elif question.type == "multiple_choice":
                distribution.update(value)
    totals = SurveyInvitation.objects.filter(survey_id=survey_id).aggregate(
        invitation_count=Count("pk"),
        completion_count=Count("pk", filter=Q(submitted=True)),
    )
    invitation_states: Counter[str] = Counter()
    reminder_states: Counter[str] = Counter()
    for row in (
        SurveyInvitation.objects.filter(survey_id=survey_id)
        .values("invitation_state", "reminder_state")
        .annotate(total=Count("pk"))
    ):
        invitation_states[row["invitation_state"]] += row["total"]
        reminder_states[row["reminder_state"]] += row["total"]
    export_states = {
        row["state"]: row["total"]
        for row in SurveyExport.objects.filter(response__survey_id=survey_id)
        .values("state")
        .annotate(total=Count("pk"))
    }
    return SurveySummary(
        response_count=sum(counts.values()),
        **totals,
        invitation_states=dict(invitation_states),
        reminder_states=dict(reminder_states),
        export_states=export_states,
        revisions=[
            RevisionSummary(
                revision_id=revision_id,
                questionnaire=bodies[revision_id],
                response_count=counts[revision_id],
                questions=[
                    QuestionSummary(
                        question_id=question.id,
                        answered_count=answered[(revision_id, question.id)],
                        distribution=dict(
                            distributions.get((revision_id, question.id), {})
                        ),
                    )
                    for question in bodies[revision_id].questions
                ],
            )
            for revision_id in sorted(bodies)
        ],
    )


def deliveries_for(
    *, survey_id: UUID, actor: CustomUser, cursor: UUID | None, limit: int
) -> SurveyDeliveriesPage:
    accessible_survey(survey_id=survey_id, actor=actor)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid_limit")
    rows = (
        SurveyExport.objects.filter(response__survey_id=survey_id)
        .select_related("connection")
        .only(
            "delivery_id",
            "connection_id",
            "connection__config_version",
            "state",
            "last_reason",
        )
        .order_by("delivery_id")
    )
    if cursor is not None:
        rows = rows.filter(delivery_id__gt=cursor)
    page = list(rows[: limit + 1])
    return SurveyDeliveriesPage(
        deliveries=[delivery_record(row) for row in page[:limit]],
        next_cursor=page[limit - 1].delivery_id if len(page) > limit else None,
    )
