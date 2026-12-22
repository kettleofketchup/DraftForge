from django.urls import path

from surveys.views.events import (
    event_surveys,
    survey_close,
    survey_invitations,
    survey_revision,
)
from surveys.views.respondent import (
    invitation_detail,
    invitation_draft,
    invitation_submit,
    pending_surveys,
)
from surveys.views.results import (
    survey_deliveries,
    survey_delivery_resume,
    survey_results,
    survey_summary,
)
from surveys.views.templates import template_detail, templates

urlpatterns = [
    path("organizations/<int:org_id>/templates/", templates),
    path("organizations/<int:org_id>/templates/<uuid:template_id>/", template_detail),
    path("events/<int:event_id>/", event_surveys),
    path("<uuid:survey_id>/revision/", survey_revision),
    path("<uuid:survey_id>/close/", survey_close),
    path("<uuid:survey_id>/invitations/", survey_invitations),
    path("<uuid:survey_id>/results/", survey_results),
    path("<uuid:survey_id>/summary/", survey_summary),
    path("<uuid:survey_id>/deliveries/", survey_deliveries),
    path(
        "<uuid:survey_id>/deliveries/<uuid:delivery_id>/resume/", survey_delivery_resume
    ),
    path("me/", pending_surveys),
    path("invitations/<uuid:invitation_id>/", invitation_detail),
    path("invitations/<uuid:invitation_id>/draft/", invitation_draft),
    path("invitations/<uuid:invitation_id>/submit/", invitation_submit),
]
