from typing import Any
from unittest.mock import patch

from events.constants import ActorRole, SeatKind, SignupMeans
from events.discord.embeds import build_announcement_v2
from events.discord.preview import build_discord_preview
from events.discord.preview_schema import EventContext
from events.discord.state import load_signups_for_embed
from events.models import Event, EventRosterSeat
from events.rosters.placement import event_rosters
from events.rosters.seats import grant_seat, hold_seat
from events.schemas import EventTaskSchema
from events.serializers import EventSerializer
from events.signups.ledger import SignupActor
from events.tests.rosters.helpers import RosterTestCase, roster

SEAT_ICONS = ("\u2705", "\U0001f39f", "\U0001f512")


def _seat_fields(fields: list[dict[str, Any]]) -> list[tuple[str, list[str]]]:
    return [
        (f["name"], f["value"].splitlines())
        for f in fields
        if f["name"].startswith(SEAT_ICONS)
    ]


def _post(event: Event) -> list[dict[str, Any]]:
    rows = load_signups_for_embed(event.pk)
    return build_announcement_v2(event, signups=rows)["embeds"][1]["fields"]


class SeatEmbedTest(RosterTestCase):
    def setUp(self) -> None:
        super().setUp()
        notify = patch("events.discord.notify_signup_changed")
        notify.start()
        self.addCleanup(notify.stop)
        self.staff = SignupActor(
            user=self.admin, role=ActorRole.STAFF, means=SignupMeans.WEB
        )

    def named(self, event: Event, name: str) -> Any:
        user = self.member()
        user.nickname = name
        user.save()
        return self.rsvp(event, user)

    def test_granted_open_and_held_seats_render(self) -> None:
        event = self.gated_event(
            roster(
                "main",
                5,
                seats=[
                    {"kind": "captain", "count": 2},
                    {"kind": "reserved", "count": 1, "label": "Sponsor"},
                ],
            ),
            max_players=5,
        )
        hold_seat(
            event_rosters(event)[0], actor=self.staff, discord_id=None, note="Secret"
        )
        self.named(event, "alpha")
        bravo = self.named(event, "bravo")
        self.assertEqual(bravo.status, "waitlisted")
        captain = EventRosterSeat.objects.filter(
            roster__event=event, kind=SeatKind.CAPTAIN
        ).first()
        grant_seat(captain, bravo, actor=self.staff, reason="captain")

        self.assertEqual(
            _seat_fields(_post(event)),
            [
                ("\u2705 Signed Up (2/5)", ["> 1. alpha", "> 2. bravo \u00b7 Captain"]),
                (
                    "\U0001f39f\ufe0f Open staff seats (2)",
                    ["> Captain", "> Sponsor"],
                ),
                ("\U0001f512 Held seats (1)", ["> Held"]),
            ],
        )

    def test_task_payload_and_preview_render_the_same_seats(self) -> None:
        event = self.gated_event(
            roster("a", 2, seats=[{"kind": "captain", "count": 1}]),
            roster("b", 2, seats=[{"kind": "reserved", "count": 1}]),
        )
        event_rosters(event)
        task_event = EventTaskSchema.model_validate(
            EventSerializer(Event.objects.get(pk=event.pk)).data
        )
        rows = load_signups_for_embed(event.pk)
        task_fields = build_announcement_v2(task_event, signups=rows)["embeds"][1][
            "fields"
        ]
        expected = [
            (
                "\U0001f39f\ufe0f Open staff seats (2)",
                ["> Captain \u00b7 A", "> Reserved \u00b7 B"],
            )
        ]
        self.assertEqual(
            [f for f in _seat_fields(task_fields) if not f[0].startswith("\u2705")],
            expected,
        )
        response = build_discord_preview(
            "signup_post",
            EventContext(type="event", event_id=event.pk),
            {},
            self.admin,
        )
        embed = response.messages[0].embeds[1].model_dump(exclude_none=True)
        self.assertEqual(
            [f for f in _seat_fields(embed["fields"]) if not f[0].startswith("\u2705")],
            expected,
        )

    def test_no_captain_seats_unless_the_template_lists_them(self) -> None:
        events = {
            "default roster": self.make_event(max_players=2),
            "template without seats": self.gated_event(
                roster("main", 2), roster("bench", 2), max_players=4
            ),
        }
        for case, event in events.items():
            with self.subTest(case):
                self.named(event, f"{case[:5]}-a")
                event_rosters(event)
                self.assertFalse(
                    EventRosterSeat.objects.filter(roster__event=event).exists()
                )
                rosters = EventSerializer(event).data["rosters"]
                self.assertTrue(rosters)
                self.assertEqual([r["seats"] for r in rosters], [[]] * len(rosters))
                fields = _post(event)
                self.assertFalse(
                    any(f["name"].startswith(SEAT_ICONS[1:]) for f in fields)
                )
                signed = next(f for f in fields if f["name"].startswith(SEAT_ICONS[0]))
                self.assertNotIn("\u00b7", signed["value"])

    def test_default_event_post_has_no_seat_fields(self) -> None:
        event = self.make_event(max_players=2)
        self.named(event, "alpha")
        names = [f["name"] for f in _post(event)]
        self.assertFalse(any(n.startswith(SEAT_ICONS[1:]) for n in names))
        self.assertEqual(
            _seat_fields(_post(event)), [("\u2705 Signed Up (1/2)", ["> 1. alpha"])]
        )
