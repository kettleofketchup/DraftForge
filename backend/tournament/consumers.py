"""Tournament-wide WebSocket consumer."""

import json
from typing import Any, Final

from channels.generic.websocket import AsyncWebsocketConsumer

from common.consumer_db import consumer_db
from draft.serializers.team import PRIVATE_EVENT_USER_FIELDS, PUBLIC_EVENT_ACTOR_FIELDS
from draft.services.team_state import recent_draft_events
from telemetry.websocket import TelemetryConsumerMixin
from tournament.models import Tournament

PUBLIC_EVENT_KEYS: Final[frozenset[str]] = frozenset(
    {"pk", "event_type", "payload", "actor", "created_at"}
)


def _strip_private(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _strip_private(item)
            for key, item in value.items()
            if key not in PRIVATE_EVENT_USER_FIELDS
        }
    if isinstance(value, list):
        return [_strip_private(item) for item in value]
    return value


def public_draft_event(event: dict[str, Any]) -> dict[str, Any]:
    public = {key: value for key, value in event.items() if key in PUBLIC_EVENT_KEYS}
    actor = public.get("actor")
    if isinstance(actor, dict):
        public["actor"] = {
            key: value
            for key, value in actor.items()
            if key in PUBLIC_EVENT_ACTOR_FIELDS
        }
    if "payload" in public:
        public["payload"] = _strip_private(public["payload"])
    return public


class TournamentConsumer(TelemetryConsumerMixin, AsyncWebsocketConsumer):
    """WebSocket consumer for tournament-wide events."""

    async def connect(self) -> None:
        await self.telemetry_connect()
        self.tournament_id = self.scope["url_route"]["kwargs"]["tournament_id"]
        self.room_group_name = f"tournament_{self.tournament_id}"

        tournament_exists = await self.tournament_exists(self.tournament_id)
        if not tournament_exists:
            await self.close()
            return

        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.accept()

        recent_events = await self.get_recent_events(self.tournament_id)
        await self.send(
            text_data=json.dumps(
                {
                    "type": "initial_events",
                    "events": [public_draft_event(e) for e in recent_events],
                }
            )
        )

    async def disconnect(self, close_code: int) -> None:
        await self.telemetry_disconnect(close_code)
        await self.channel_layer.group_discard(self.room_group_name, self.channel_name)

    async def receive(self, text_data: str) -> None:
        # Read-only WebSocket - ignore incoming messages
        pass

    async def draft_event(self, event: dict[str, Any]) -> None:
        """Forward a draft.event as the public event plus only the draft id."""
        message: dict[str, Any] = {
            "type": "draft_event",
            "event": public_draft_event(event["payload"]),
        }
        pk = (event.get("draft_state") or {}).get("pk")
        if pk is not None:
            message["draft_state"] = {"pk": pk}
        await self.send(text_data=json.dumps(message))

    async def lobby_event(self, event: dict[str, object]) -> None:
        """A game's dota_lobby lobby changed (lobby.broadcast). No password."""
        await self.send(
            text_data=json.dumps(
                {
                    "type": "lobby_event",
                    "game_id": event.get("game_id"),
                    "game_lobby_id": event.get("game_lobby_id"),
                    "state": event.get("state"),
                    "match_id": event.get("match_id"),
                    "provisional_winner_side": event.get("provisional_winner_side"),
                }
            )
        )

    async def bracket_update(self, event: dict[str, object]) -> None:
        """A game's bracket data changed; clients refetch the bracket."""
        await self.send(
            text_data=json.dumps(
                {"type": "bracket_update", "game_id": event.get("game_id")}
            )
        )

    async def tournament_update(self, event: dict[str, object]) -> None:
        """Teams, members, placements or settings changed; clients refetch."""
        await self.send(
            text_data=json.dumps(
                {
                    "type": "tournament_update",
                    "kind": event.get("kind"),
                    "team_id": event.get("team_id"),
                }
            )
        )

    @consumer_db
    def tournament_exists(self, tournament_id: int) -> bool:
        return Tournament.objects.filter(pk=tournament_id).exists()

    @consumer_db
    def get_recent_events(
        self, tournament_id: int, limit: int = 20
    ) -> list[dict[str, Any]]:
        return recent_draft_events(tournament_id, limit)
