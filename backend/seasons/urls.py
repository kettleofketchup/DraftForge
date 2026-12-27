from django.urls import path

from seasons.views.divisions import season_division, season_divisions
from seasons.views.seasons import season_detail, season_transition

urlpatterns = [
    path("<int:season_id>/", season_detail),
    path("<int:season_id>/transition/", season_transition),
    path("<int:season_id>/divisions/", season_divisions),
    path("<int:season_id>/divisions/<int:division_id>/", season_division),
]
