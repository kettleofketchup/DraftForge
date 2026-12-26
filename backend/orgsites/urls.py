from django.urls import path

from orgsites.views import org_subdomain, site

urlpatterns = [
    path("api/site/", site, name="org-site"),
    path(
        "api/organizations/<int:org_id>/subdomain/",
        org_subdomain,
        name="org-subdomain",
    ),
]
