"""Populate the organization theme E2E data (tests.data.org_theme).

Every row is keyed by pk or name, so a rerun repairs rows and keeps their pks.
"""

from datetime import timedelta
from typing import Any

from django.db import transaction
from django.test import override_settings

from app.models import CustomUser
from common.cache_utils import invalidate_model, invalidate_obj
from draft.models import DraftTeam, HeroDraft
from events.constants import EventState
from events.models import Event
from league.models import League
from org.models import Organization
from org.theme.schemas import OrgThemeUpdate
from org.theme.service import clear_org_theme, set_org_theme
from tests.data.models import TestLeague, TestOrganization, TestUser
from tests.data.org_theme import (
    EDITOR_ORG,
    EDITOR_THEME,
    EVENT_ONLY_TOURNAMENT,
    PLAIN_LEAGUE,
    PLAIN_ORG,
    PLAIN_TOURNAMENT,
    THEME_ADMIN,
    THEME_DATE,
    THEME_STAFF,
    THEMED_EVENT,
    THEMED_LEAGUE,
    THEMED_ORG,
    THEMED_TEAMS,
    THEMED_THEME,
    THEMED_TOURNAMENT,
)
from tests.populate.utils import ensure_org_user
from tournament.models import Game, Team, Tournament
from user.models import PositionsModel


def _ensure_user(data: TestUser) -> CustomUser:
    user = CustomUser.objects.filter(pk=data.pk).first()
    if user is None:
        user = CustomUser(pk=data.pk, positions=PositionsModel.objects.create())
        user.set_unusable_password()
    user.username = data.username
    user.nickname = data.nickname
    user.discordId = data.discord_id
    user.save()
    return user


def _ensure_org(data: TestOrganization) -> Organization:
    org, _ = Organization.objects.update_or_create(
        pk=data.pk,
        defaults={
            "name": data.name,
            "description": data.description,
            "logo": data.logo,
            "timezone": data.timezone,
        },
    )
    return org


def _ensure_league(data: TestLeague, org: Organization) -> League:
    league, _ = League.objects.update_or_create(
        steam_league_id=data.steam_league_id,
        defaults={"name": data.name, "organization": org},
    )
    return league


def _ensure_tournament(name: str, league: League | None) -> Tournament:
    tournament, _ = Tournament.objects.update_or_create(
        name=name,
        defaults={"date_played": THEME_DATE, "state": "past", "league": league},
    )
    return tournament


def _ensure_hero_draft(tournament: Tournament) -> None:
    # No captains, so the waiting draft never shows anyone an active-draft banner.
    teams = [
        Team.objects.get_or_create(
            tournament=tournament, name=name, defaults={"draft_order": order}
        )[0]
        for order, name in enumerate(THEMED_TEAMS, start=1)
    ]
    game, _ = Game.objects.get_or_create(
        tournament=tournament,
        round=1,
        bracket_type="winners",
        position=0,
        defaults={"radiant_team": teams[0], "dire_team": teams[1]},
    )
    if HeroDraft.objects.nocache().filter(game=game).exists():
        return
    # Offline hosts have only the shipped hero registry, which TEST bypasses.
    with override_settings(TEST=False):
        draft = HeroDraft.objects.create(game=game)
    for team in teams:
        DraftTeam.objects.create(draft=draft, tournament_team=team)


def _ensure_event(org: Organization, tournament: Tournament) -> None:
    Event.objects.update_or_create(
        organization=org,
        name=THEMED_EVENT,
        defaults={
            "description": "Organization theme E2E scenario.",
            "scheduled_at": THEME_DATE,
            "ends_at": THEME_DATE + timedelta(hours=3),
            "state": EventState.COMPLETED,
            "tournament": tournament,
            "tournament_name": tournament.name,
            "discord_announcement": False,
            "discord_mark_interested": False,
        },
    )


def reset_editor_org_theme() -> None:
    editor = Organization.objects.get(pk=EDITOR_ORG.pk)
    set_org_theme(editor, actor=None, config=OrgThemeUpdate(**EDITOR_THEME))


@transaction.atomic
def populate_org_theme_data(force: bool = False) -> None:
    print("  Populating organization theme E2E data...")
    admin = _ensure_user(THEME_ADMIN)
    staff = _ensure_user(THEME_STAFF)
    themed, plain, editor = (
        _ensure_org(data) for data in (THEMED_ORG, PLAIN_ORG, EDITOR_ORG)
    )
    for org in (themed, editor):
        org.admins.set([admin])
        org.staff.set([staff])
        ensure_org_user(admin, org)
        ensure_org_user(staff, org)
    set_org_theme(themed, actor=None, config=OrgThemeUpdate(**THEMED_THEME))
    clear_org_theme(plain, actor=None)
    reset_editor_org_theme()

    tournament = _ensure_tournament(
        THEMED_TOURNAMENT, _ensure_league(THEMED_LEAGUE, themed)
    )
    _ensure_hero_draft(tournament)
    _ensure_event(themed, _ensure_tournament(EVENT_ONLY_TOURNAMENT, None))
    _ensure_tournament(PLAIN_TOURNAMENT, _ensure_league(PLAIN_LEAGUE, plain))

    for org in (themed, plain, editor):
        invalidate_obj(org)
    for model in (CustomUser, Event, League, Tournament):
        invalidate_model(model)


def org_theme_test_data() -> dict[str, Any]:
    """PKs the specs look up (never hardcoded there)."""
    tournaments = dict(
        Tournament.objects.nocache()
        .filter(name__in=(THEMED_TOURNAMENT, EVENT_ONLY_TOURNAMENT, PLAIN_TOURNAMENT))
        .values_list("name", "pk")
    )
    tournament_pk = tournaments[THEMED_TOURNAMENT]
    return {
        "themed_org_pk": THEMED_ORG.pk,
        "plain_org_pk": PLAIN_ORG.pk,
        "editor_org_pk": EDITOR_ORG.pk,
        "admin_pk": THEME_ADMIN.pk,
        "staff_pk": THEME_STAFF.pk,
        "league_pk": League.objects.nocache()
        .get(steam_league_id=THEMED_LEAGUE.steam_league_id)
        .pk,
        "event_pk": Event.objects.nocache()
        .get(organization_id=THEMED_ORG.pk, name=THEMED_EVENT)
        .pk,
        "tournament_pk": tournament_pk,
        "event_only_tournament_pk": tournaments[EVENT_ONLY_TOURNAMENT],
        "plain_tournament_pk": tournaments[PLAIN_TOURNAMENT],
        "herodraft_pk": HeroDraft.objects.nocache()
        .get(game__tournament_id=tournament_pk)
        .pk,
    }
