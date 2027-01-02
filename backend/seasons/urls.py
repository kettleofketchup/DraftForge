from django.urls import path

from seasons.views.divisions import season_division, season_divisions
from seasons.views.matches import (
    match_cancel,
    match_confirm,
    match_reject_report,
    match_report,
    match_report_respond,
    match_reschedule,
    match_result,
    match_schedule,
    reschedule_respond,
    reschedule_withdraw,
    schedule_generate,
    season_match,
    season_matches,
)
from seasons.views.notifications import my_notifications, season_notifications
from seasons.views.seasons import season_detail, season_transition
from seasons.views.standings import playoffs_generate, season_standings
from seasons.views.teams import (
    eligible_users,
    season_team,
    season_teams,
    team_decision,
    team_division,
    team_member,
    team_members,
    team_withdraw,
)
from seasons.views.templates import season_save_as_template

urlpatterns = [
    path("<int:season_id>/", season_detail),
    path("<int:season_id>/transition/", season_transition),
    path("<int:season_id>/save-as-template/", season_save_as_template),
    path("<int:season_id>/notifications/", season_notifications),
    path("<int:season_id>/my-notifications/", my_notifications),
    path("<int:season_id>/divisions/", season_divisions),
    path("<int:season_id>/divisions/<int:division_id>/", season_division),
    path("<int:season_id>/eligible-users/", eligible_users),
    path("<int:season_id>/teams/", season_teams),
    path("<int:season_id>/teams/<int:team_id>/", season_team),
    path("<int:season_id>/teams/<int:team_id>/members/", team_members),
    path(
        "<int:season_id>/teams/<int:team_id>/members/<int:user_id>/",
        team_member,
    ),
    path("<int:season_id>/teams/<int:team_id>/withdraw/", team_withdraw),
    path("<int:season_id>/teams/<int:team_id>/decision/", team_decision),
    path("<int:season_id>/teams/<int:team_id>/division/", team_division),
    path("<int:season_id>/schedule/generate/", schedule_generate),
    path("<int:season_id>/standings/", season_standings),
    path("<int:season_id>/playoffs/generate/", playoffs_generate),
    path("<int:season_id>/matches/", season_matches),
    path("<int:season_id>/matches/<int:match_id>/", season_match),
    path("<int:season_id>/matches/<int:match_id>/report/", match_report),
    path(
        "<int:season_id>/matches/<int:match_id>/report/respond/",
        match_report_respond,
    ),
    path("<int:season_id>/matches/<int:match_id>/confirm/", match_confirm),
    path("<int:season_id>/matches/<int:match_id>/reject-report/", match_reject_report),
    path("<int:season_id>/matches/<int:match_id>/result/", match_result),
    path("<int:season_id>/matches/<int:match_id>/cancel/", match_cancel),
    path("<int:season_id>/matches/<int:match_id>/schedule/", match_schedule),
    path("<int:season_id>/matches/<int:match_id>/reschedule/", match_reschedule),
    path(
        "<int:season_id>/matches/<int:match_id>/reschedule/<int:proposal_id>/respond/",
        reschedule_respond,
    ),
    path(
        "<int:season_id>/matches/<int:match_id>/reschedule/<int:proposal_id>/withdraw/",
        reschedule_withdraw,
    ),
]
