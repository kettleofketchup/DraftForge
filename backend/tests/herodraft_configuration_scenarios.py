"""Dedicated synthetic roots; drafts are created only by the ordinary API."""

from datetime import time, timedelta
from typing import Annotated, Any, Literal
from uuid import uuid4

from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError
from rest_framework.decorators import (
    api_view,
    authentication_classes,
    permission_classes,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

from app.models import CustomUser
from common.cache_utils import invalidate_obj
from common.utils import isTestEnvironment
from draft.services.configuration.registry import (
    RegistrySubject,
    bind_fixture_subject,
    unbind_fixture_subject,
)
from draft.services.configuration.resolution import configuration_for_new_game
from events.models import Event, EventRepeater, OrgEventDefaults
from events.tournament_sync import create_tournament_for_event
from league.models import League
from org.models import Organization
from tournament.models import Game, Team, Tournament


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal[
        "supported",
        "deadlock_supported",
        "deadlock_preset_controls",
        "deadlock_collision",
        "missing_config",
        "malformed_config",
        "unknown_config",
        "revision_reset",
    ]


class CleanupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cleanup_token: Annotated[str, StringConstraints(min_length=1, max_length=4096)]


SELECTION: dict[str, object] = {
    "schema_version": 1,
    "preset_key": "synthetic-deadlock-16",
    "preset_version": "1",
}
DEADLOCK_SELECTION: dict[str, object] = {
    "schema_version": 1,
    "preset_key": "deadlock-18",
    "preset_version": "1",
}
CONTROLS_SELECTION: dict[str, object] = {
    "schema_version": 1,
    "preset_key": "deadlock-16",
    "preset_version": "1",
}
SALT = "herodraft-configuration-scenario-cleanup-v1"


@api_view(["POST", "DELETE"])
@authentication_classes([])
@permission_classes([AllowAny])
def configuration_scenario(request: Request) -> Response:
    if not isTestEnvironment(request):
        return Response({"detail": "Not Found"}, status=404)
    if request.method == "DELETE":
        try:
            body = CleanupRequest.model_validate(request.data)
            roots = signing.loads(body.cleanup_token, salt=SALT, max_age=86400)
        except (signing.BadSignature, ValidationError):
            return Response({"detail": "Invalid cleanup token"}, status=400)
        unbind_fixture_subject(RegistrySubject("event", roots["event_id"]))
        with transaction.atomic():
            Tournament.objects.filter(
                Q(pk=roots["tournament_id"])
                | Q(source_event__organization_id=roots["organization_id"])
            ).delete()
            Organization.objects.filter(pk=roots["organization_id"]).delete()
            CustomUser.objects.filter(pk__in=roots["actor_ids"]).delete()
        return Response(status=204)
    try:
        kind = ScenarioRequest.model_validate(request.data).kind
    except ValidationError:
        return Response({"detail": "Unknown configuration scenario"}, status=400)
    subject: RegistrySubject | None = None
    try:
        with transaction.atomic():
            tag = uuid4().hex
            synthetic = kind in {"deadlock_collision", "revision_reset"}
            controls = kind == "deadlock_preset_controls"
            deadlock = synthetic or controls or kind == "deadlock_supported"
            selection: dict[str, object] | None = (
                SELECTION
                if synthetic
                else DEADLOCK_SELECTION
                if kind == "deadlock_supported"
                else CONTROLS_SELECTION
                if controls
                else None
            )
            stored = selection if kind != "revision_reset" else None
            size = 6 if deadlock else 5
            org = Organization.objects.create(name=f"Configuration fixture {tag}")
            league = League.objects.create(
                name="Configuration fixture league", organization=org
            )
            staff = CustomUser.objects.create_user(
                username=f"configuration_staff_{tag}", is_staff=True
            )
            org.admins.add(staff)
            invalidate_obj(org)
            actors = [staff]
            org_admin: CustomUser | None = None
            repeater: EventRepeater | None = None
            five_player: Event | None = None
            if controls:
                org_admin = CustomUser.objects.create_user(
                    username=f"configuration_admin_{tag}"
                )
                org.admins.add(org_admin)
                invalidate_obj(org)
                actors.append(org_admin)
                OrgEventDefaults.objects.create(
                    organization=org,
                    tournament_league=league,
                    game_type=2,
                    people_per_team=6,
                    hero_draft_config=selection,
                )
                repeater = EventRepeater.objects.create(
                    organization=org,
                    name="Deadlock preset controls series",
                    frequency="weekly",
                    day_of_week=1,
                    time_of_day=time(20, 0),
                    starts_at=(timezone.now() + timedelta(days=30)).date(),
                    is_active=False,
                    created_by=org_admin,
                    tournament_league=league,
                    game_type=2,
                    people_per_team=6,
                    hero_draft_config=selection,
                )
                five_player = Event.objects.create(
                    organization=org,
                    name="Five-player Deadlock fixture",
                    scheduled_at=timezone.now() + timedelta(days=2),
                    tournament_name=f"Five-player fixture {tag}",
                    tournament_league=league,
                    game_type=2,
                    people_per_team=5,
                    number_of_teams=2,
                    discord_send_draft_link=False,
                    discord_send_herodraft_link=False,
                )
            event = Event.objects.create(
                organization=org,
                name="Synthetic configuration fixture"
                if synthetic
                else "Deadlock preset controls fixture"
                if controls
                else "Deadlock configuration fixture"
                if deadlock
                else "Dota configuration fixture",
                scheduled_at=timezone.now() + timedelta(days=1),
                tournament_name=f"Configuration fixture {tag}",
                tournament_league=league,
                game_type=2 if deadlock else 1,
                people_per_team=size,
                number_of_teams=2,
                auto_create_hero_drafts=False,
                discord_send_draft_link=False,
                discord_send_herodraft_link=False,
                hero_draft_config=stored,
                hero_timer_enabled=False,
            )
            if synthetic:
                subject = RegistrySubject("event", event.pk)
                bind_fixture_subject(subject, "synthetic-v1")
            tournament = create_tournament_for_event(event)
            teams = []
            for slot in range(2):
                members = [
                    CustomUser.objects.create_user(
                        username=f"configuration_{tag}_{slot}_{i}"
                    )
                    for i in range(size)
                ]
                actors.extend(members)
                team = Team.objects.create(
                    tournament=tournament,
                    name=f"Fixture team {slot + 1}",
                    captain=members[0],
                    draft_order=slot + 1,
                )
                team.members.set(members)
                tournament.users.add(*members)
                teams.append(team)
            game = Game.objects.create(
                tournament=tournament,
                radiant_team=teams[0],
                dire_team=teams[1],
                round=1,
                position=0,
                bracket_type="winners",
            )
            snapshot = (
                None
                if kind == "revision_reset"
                else configuration_for_new_game(game).model_dump(mode="json")
            )
            roots: dict[str, Any] = {
                "organization_id": org.pk,
                "event_id": event.pk,
                "tournament_id": tournament.pk,
                "actor_ids": [actor.pk for actor in actors],
            }
            return Response(
                {
                    "kind": kind,
                    "synthetic_only": synthetic,
                    "event_id": event.pk,
                    "tournament_id": tournament.pk,
                    "game_id": game.pk,
                    "draft_id": None,
                    "draft_config": snapshot,
                    "configuration_revision": 1,
                    "selection": selection,
                    "staff_id": staff.pk,
                    "org_id": org.pk,
                    "org_admin_id": org_admin.pk if org_admin else None,
                    "repeater_id": repeater.pk if repeater else None,
                    "five_player_event_id": five_player.pk if five_player else None,
                    "captain_ids": [team.captain_id for team in teams],
                    "member_ids": list(
                        teams[0]
                        .members.exclude(pk=teams[0].captain_id)
                        .values_list("pk", flat=True)
                    ),
                    "cleanup_token": signing.dumps(roots, salt=SALT),
                },
                status=201,
            )
    except Exception:
        if subject is not None:
            unbind_fixture_subject(subject)
        raise
