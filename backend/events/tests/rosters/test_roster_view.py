import json
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import requests
from django.core.cache import cache
from django.utils import timezone as tz
from rest_framework.test import APIClient

from app.models import CustomUser
from discordbot.services.roles import invalidate_guild_roles
from events.constants import RosterPlacement, SeatKind
from events.models import Event, EventRosterSeat
from events.rosters.placement import event_rosters
from events.signups.line import waitlist_ranks
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster
from org.conduct.constants import Outcome
from org.feature_keys import FeatureKey
from org.features import set_org_feature
from org.models import OrgUser
from org.models_conduct import AttendanceOutcome, OrgConductSettings

ROLE_ID = "555555555555555555"
OTHER_ROLE_ID = "666666666666666666"
GUILD_ID = "4242"
ENTRY_KEYS = {
    "signup",
    "user",
    "status",
    "commitment",
    "fill_tier",
    "placement_locked",
    "forced",
    "priority_role_id",
    "line_seq",
    "signed_up_at",
    "placed_at",
    "in_special_seat",
    "seat_kind",
}


@patch("events.discord.notify_signup_changed")
class RosterViewTests(RosterTestCase):
    def url(self, event: Event) -> str:
        return f"/api/events/{event.pk}/rosters/"

    def view_as(self, event: Event, user: CustomUser | None) -> dict[str, Any]:
        client = APIClient()
        if user is not None:
            client.force_authenticate(user)
        response = client.get(self.url(event))
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def viewers(self) -> list[CustomUser | None]:
        return [self.admin, self.unrelated_user, None]

    def flagged_member(self) -> CustomUser:
        user = self.make_user()
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        now = tz.now()
        for days in range(1, 5):
            AttendanceOutcome.objects.create(
                organization=self.org,
                org_user=org_user,
                event=None,
                event_name="Past Event",
                event_starts_at=now - timedelta(days=days),
                outcome=Outcome.NO_SHOW,
                finalized_at=now,
            )
        return user

    def test_held_seat_redacted_for_member_and_anonymous(self, _notify: object) -> None:
        event = self.gated_event(roster("main", 3))
        EventRosterSeat.objects.create(
            roster=event_rosters(event)[0],
            kind=SeatKind.HELD,
            held_for_note="streamer",
            held_for_discord_id="123",
        )
        staff = self.view_as(event, self.admin)["rosters"][0]["held"][0]
        self.assertEqual(
            (staff["held_for_note"], staff["held_for_discord_id"]), ("streamer", "123")
        )
        for user in (self.unrelated_user, None):
            with self.subTest(user=user):
                held = self.view_as(event, user)["rosters"][0]["held"][0]
                self.assertEqual(
                    (held["held_for_note"], held["held_for_discord_id"]), ("", "")
                )

    def test_reserved_seat_role_id_present(self, _notify: object) -> None:
        event = self.gated_event(
            roster(
                "main",
                3,
                seats=[
                    {"kind": "priority", "count": 1, "role_id": ROLE_ID},
                    {"kind": "reserved", "count": 1},
                ],
            )
        )
        seats = self.view_as(event, None)["rosters"][0]["seats"]
        by_kind = {seat["kind"]: seat for seat in seats}
        self.assertEqual(by_kind["priority"]["role_id"], ROLE_ID)
        self.assertEqual(by_kind["reserved"]["role_id"], "")
        self.assertEqual(
            (by_kind["priority"]["role_name"], by_kind["priority"]["role_color"]),
            ("", 0),
        )

    def test_entry_key_set_is_public(self, _notify: object) -> None:
        event = self.gated_event(roster("main", 2))
        self.rsvp(event, self.make_user())
        main = self.view_as(event, None)["rosters"][0]["main"]
        self.assertEqual(set(main[0]), ENTRY_KEYS)

    def test_fill_is_line_order_across_tiers(self, _notify: object) -> None:
        event = self.gated_event(roster("main", 1, [mmr_gate(min=4000)]))
        self.rsvp(event, self.member(4500))
        far = self.rsvp(event, self.member(3600))
        near_a = self.rsvp(event, self.member(4200))
        near_b = self.rsvp(event, self.member(4300))
        self.assertEqual([s.fill_tier for s in (far, near_a, near_b)], [1, 0, 0])
        self.assertLess(far.line_seq, near_a.line_seq)
        self.assertLess(near_a.line_seq, near_b.line_seq)

        fill = self.view_as(event, None)["rosters"][0]["fill"]
        self.assertEqual([e["signup"] for e in fill], [near_a.pk, near_b.pk, far.pk])
        ranks = waitlist_ranks(event)
        for tier in (0, 1):
            in_tier = [e["signup"] for e in fill if e["fill_tier"] == tier]
            self.assertEqual(in_tier, sorted(in_tier, key=ranks.__getitem__))

    def test_back_of_line_does_not_reorder_fill(self, _notify: object) -> None:
        set_org_feature(self.org, FeatureKey.CONDUCT, enabled=True, actor=None)
        OrgConductSettings.objects.create(
            organization=self.org, back_of_line_enabled=True
        )
        event = self.make_event(max_players=1)
        self.rsvp(event, self.make_user())
        flagged = self.rsvp(event, self.flagged_member())
        clean = self.rsvp(event, self.make_user())
        for user in self.viewers():
            with self.subTest(user=user):
                fill = self.view_as(event, user)["rosters"][0]["fill"]
                self.assertEqual([e["signup"] for e in fill], [flagged.pk, clean.pk])

    def test_awaiting_and_out_of_range_split(self, _notify: object) -> None:
        event = self.gated_event(
            roster("a", 2, [mmr_gate(min=3000)]), roster("b", 2, [mmr_gate(max=5000)])
        )
        awaiting = self.rsvp(event, self.member(4000))
        out = self.rsvp(event, self.member())
        self.assertEqual(awaiting.placement, RosterPlacement.AWAITING_SORT)
        self.assertEqual(out.placement, RosterPlacement.OUT_OF_RANGE)

        view = self.view_as(event, self.unrelated_user)
        self.assertEqual([e["signup"] for e in view["awaiting_sort"]], [awaiting.pk])
        self.assertEqual([e["signup"] for e in view["out_of_range"]], [out.pk])
        in_fill = {e["signup"] for r in view["rosters"] for e in r["fill"]}
        self.assertFalse(in_fill & {awaiting.pk, out.pk})

    def test_unknown_event_404(self, _notify: object) -> None:
        self.assertEqual(
            APIClient().get("/api/events/999999/rosters/").status_code, 404
        )

    def priority_event(self) -> Event:
        return self.gated_event(
            roster(
                "main",
                3,
                seats=[
                    {"kind": "priority", "count": 1, "role_id": ROLE_ID},
                    {"kind": "reserved", "count": 1},
                ],
            )
        )

    def link_guild(self) -> None:
        self.org.discord_server_id = GUILD_ID
        self.org.save()
        self.addCleanup(invalidate_guild_roles, GUILD_ID)
        invalidate_guild_roles(GUILD_ID)

    def test_priority_role_display_for_every_viewer(self, _notify: object) -> None:
        self.link_guild()
        cache.set(
            f"discord_roles_{GUILD_ID}",
            [
                {"id": ROLE_ID, "name": "Support", "color": 3447003},
                {"id": OTHER_ROLE_ID, "name": "Secretrole", "color": 15158332},
            ],
        )
        event = self.priority_event()
        payload = self.view_as(event, None)
        by_kind = {s["kind"]: s for s in payload["rosters"][0]["seats"]}
        self.assertEqual(
            (by_kind["priority"]["role_name"], by_kind["priority"]["role_color"]),
            ("Support", 3447003),
        )
        self.assertEqual(
            (by_kind["reserved"]["role_name"], by_kind["reserved"]["role_color"]),
            ("", 0),
        )
        self.assertNotIn("Secretrole", json.dumps(payload))

    def test_role_fetch_error_leaves_blanks(self, _notify: object) -> None:
        self.link_guild()
        event = self.priority_event()
        with (
            patch(
                "discordbot.services.roles._fetch_guild_roles",
                side_effect=requests.ConnectionError,
            ),
            patch("discordbot.services.roles.log") as log,
        ):
            seats = self.view_as(event, None)["rosters"][0]["seats"]
        log.warning.assert_called_once_with(
            "guild_roles_unavailable",
            system="events",
            subsystem="rosters",
            guild_id=GUILD_ID,
        )
        priority = next(s for s in seats if s["kind"] == "priority")
        self.assertEqual((priority["role_name"], priority["role_color"]), ("", 0))

    def test_no_discord_call_without_priority_seats(self, _notify: object) -> None:
        self.link_guild()
        reserved_only = self.gated_event(
            roster("main", 3, seats=[{"kind": "reserved", "count": 1}])
        )
        with patch("events.rosters.read_model.guild_role_display") as display:
            self.view_as(reserved_only, None)
        display.assert_not_called()

        self.org.discord_server_id = ""
        self.org.save()
        event = self.priority_event()
        with patch("events.rosters.read_model.guild_role_display") as display:
            self.view_as(event, None)
        display.assert_not_called()
