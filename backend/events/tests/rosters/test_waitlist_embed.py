from typing import Any
from unittest.mock import patch

from app.models import CustomUser
from events.constants import RosterPlacement, SignupStatus
from events.discord.embeds import EMBED_FIELD_VALUE_LIMIT, build_announcement_v2
from events.discord.preview import build_discord_preview
from events.discord.preview_schema import EventContext
from events.discord.state import load_signups_for_embed
from events.models import Event, EventSignup
from events.tests.rosters.helpers import RosterTestCase, mmr_gate, roster

WAITLIST_ICONS = ("\U0001f4cb", "\u23f3", "\U0001f6ab")


def _waitlist_fields(fields: list[dict[str, Any]]) -> list[tuple[str, list[str]]]:
    return [
        (f["name"], f["value"].splitlines())
        for f in fields
        if f["name"].startswith(WAITLIST_ICONS)
    ]


def _post_fields(event: Event) -> list[dict[str, Any]]:
    rows = load_signups_for_embed(event.pk)
    return build_announcement_v2(event, signups=rows)["embeds"][1]["fields"]


class GatedWaitlistEmbedTest(RosterTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.event = self.gated_event(
            roster("upper", 1, [mmr_gate(min=4000)]),
            roster("lower", 1, [mmr_gate(max=3000)]),
        )
        self.names: dict[str, CustomUser] = {}
        for name, mmr in [
            ("upper_seat", 5000),
            ("lower_seat", 2000),
            ("tie", 3500),
            ("unranked", None),
            ("lower_t1", 3300),
            ("upper_fill", 5000),
            ("lower_fill", 2000),
        ]:
            user = self.member(mmr)
            user.nickname = name
            user.save()
            self.names[name] = user
            self.rsvp(self.event, user)

    def _signup(self, name: str) -> EventSignup:
        return EventSignup.objects.get(event=self.event, user=self.names[name])

    def test_engine_places_the_fixture_as_expected(self) -> None:
        got = {
            name: (s.status, s.placement, s.fill_tier)
            for name in self.names
            for s in [self._signup(name)]
        }
        waiting = SignupStatus.WAITLISTED
        self.assertEqual(got["tie"], (waiting, RosterPlacement.AWAITING_SORT, None))
        self.assertEqual(got["unranked"], (waiting, RosterPlacement.OUT_OF_RANGE, None))
        self.assertEqual(got["lower_t1"], (waiting, RosterPlacement.FILL, 1))
        self.assertEqual(got["upper_fill"], (waiting, RosterPlacement.FILL, 0))
        self.assertEqual(got["lower_fill"], (waiting, RosterPlacement.FILL, 0))

    def test_waitlist_groups_by_roster_then_held_rows_last(self) -> None:
        self.assertEqual(
            _waitlist_fields(_post_fields(self.event)),
            [
                ("\U0001f4cb Waitlisted \u00b7 Upper (1)", ["> 1. upper_fill"]),
                (
                    "\U0001f4cb Waitlisted \u00b7 Lower (2)",
                    ["> 1. lower_fill", "> 2. lower_t1 *(tier 1)*"],
                ),
                ("\u23f3 Awaiting roster (1)", ["> tie"]),
                ("\U0001f6ab Outside skill range (1)", ["> unranked"]),
            ],
        )

    def test_preview_shows_the_same_waitlist(self) -> None:
        response = build_discord_preview(
            "signup_post",
            EventContext(type="event", event_id=self.event.pk),
            {},
            self.admin,
        )
        embed = response.messages[0].embeds[1].model_dump(exclude_none=True)
        self.assertEqual(
            _waitlist_fields(embed["fields"]),
            _waitlist_fields(_post_fields(self.event)),
        )


class SingleRosterGatedWaitlistTest(RosterTestCase):
    def test_tiers_and_out_of_range_without_roster_names(self) -> None:
        event = self.gated_event(roster("main", 1, [mmr_gate(min=4000)]))
        for name, mmr in [
            ("seat", 5000),
            ("near", 3800),
            ("unranked", None),
            ("fill", 4500),
        ]:
            user = self.member(mmr)
            user.nickname = name
            user.save()
            self.rsvp(event, user)
        self.assertEqual(
            _waitlist_fields(_post_fields(event)),
            [
                ("\U0001f4cb Waitlisted (2)", ["> 1. fill", "> 2. near *(tier 1)*"]),
                ("\U0001f6ab Outside skill range (1)", ["> unranked"]),
            ],
        )


class DefaultWaitlistUnchangedTest(RosterTestCase):
    def test_default_event_waitlist_field_matches_main(self) -> None:
        event = self.make_event(max_players=1)
        for name in ["seated", "alpha", "bravo", "charlie"]:
            user = self.member()
            user.nickname = name
            user.save()
            self.rsvp(event, user)
        fields = _post_fields(event)
        waitlist = [f for f in fields if f["name"].startswith(WAITLIST_ICONS)]
        self.assertEqual(
            waitlist,
            [
                {
                    "name": "\U0001f4cb Waitlisted (3)",
                    "value": "> 1. alpha\n> 2. bravo\n> 3. charlie",
                    "inline": True,
                }
            ],
        )
        self.assertIs(fields[-1], waitlist[0])


class WaitlistFieldLimitTest(RosterTestCase):
    def test_long_waitlist_splits_under_the_field_limit(self) -> None:
        event = self.make_event(max_players=1)
        for i in range(41):
            user = self.member()
            user.nickname = f"{i:02d}-" + "x" * 28
            user.save()
            self.rsvp(event, user)
        with patch("events.discord.embeds.get_event_signups") as fetch:
            fetch.return_value = load_signups_for_embed(event.pk)
            fields = build_announcement_v2(event)["embeds"][1]["fields"]
        waitlist = [f for f in fields if f["name"].startswith(WAITLIST_ICONS)]
        self.assertGreater(len(waitlist), 1)
        self.assertEqual(waitlist[1]["name"], "\U0001f4cb Waitlisted (40) (cont.)")
        for field in waitlist:
            self.assertLessEqual(len(field["value"]), EMBED_FIELD_VALUE_LIMIT)
        lines = [line for f in waitlist for line in f["value"].splitlines()]
        self.assertEqual(len(lines), 40)
        self.assertTrue(lines[-1].startswith("> 40. 40-"))
