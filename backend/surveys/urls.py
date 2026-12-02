from django.urls import path

from surveys.views.respondent import (
    invitation_detail,
    invitation_draft,
    invitation_submit,
    pending_surveys,
)

urlpatterns = [
    path("me/", pending_surveys),
    path("invitations/<uuid:invitation_id>/", invitation_detail),
    path("invitations/<uuid:invitation_id>/draft/", invitation_draft),
    path("invitations/<uuid:invitation_id>/submit/", invitation_submit),
]
