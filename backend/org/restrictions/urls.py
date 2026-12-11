from django.urls import path

from org.restrictions.views import (
    lift_member_rsvp_restriction,
    member_rsvp_restrictions,
    org_rsvp_restrictions,
)

urlpatterns = [
    path(
        "rsvp-restrictions/",
        org_rsvp_restrictions,
        name="org-rsvp-restrictions",
    ),
    path(
        "members/<int:user_id>/rsvp-restrictions/",
        member_rsvp_restrictions,
        name="org-member-rsvp-restrictions",
    ),
    path(
        "members/<int:user_id>/rsvp-restrictions/<int:restriction_id>/lift/",
        lift_member_rsvp_restriction,
        name="org-member-rsvp-restriction-lift",
    ),
]
