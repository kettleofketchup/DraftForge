from django.urls import path

from orgsites.views import org_subdomain

urlpatterns = [
    path(
        "api/organizations/<int:org_id>/subdomain/",
        org_subdomain,
        name="org-subdomain",
    ),
]
