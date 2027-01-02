import re
from datetime import timedelta
from typing import Any

from django.utils import timezone

from org.models import Organization
from seasons.api_schemas import ReportedGame, ResultRequest
from seasons.models import Season, SeasonMatch, SeasonNotice, SeasonTeam
from seasons.notices.catalog import CATALOG
from seasons.notices.plan import plan_notice
from seasons.notices.schemas import (
    ChannelPart,
    NoticeFacts,
    PlanOut,
    default_notifications,
)
from seasons.services.lifecycle import transition
from seasons.services.playoffs import season_champion
from seasons.services.results import (
    confirm,
    enter_result,
    reject_report,
    report,
    respond_report,
)
from seasons.services.schedule import generate_next_swiss_round
from seasons.services.withdrawal import withdraw_team
from seasons.tests.fixtures import (
    complete_round,
    make_closed_season,
    make_season,
    start_season,
)
from seasons.tests.test_notice_emit import EmitCase

OPEN = "season.registration_open"
ROUND = "season.round_posted"
RESULTS = "season.results_posted"
BRACKET = "season.bracket_posted"
CHAMPION = "season.champion_posted"
POSTS = (OPEN, ROUND, RESULTS, BRACKET, CHAMPION)
CHANNEL = "100000000000000001"
GUILD = "200000000000000001"


class PostCase(EmitCase):
    def setUp(self) -> None:
        super().setUp()
        Organization.objects.filter(pk=self.org.pk).update(
            discord_server_id=GUILD, members_private=True
        )
        self.notifications = {**default_notifications(), "channel_id": CHANNEL}

    def custom(self, key: str, text: str) -> None:
        self.notifications["messages"] = [{"key": key, "custom_text": text}]

    def closed(self, teams: int = 4, **overrides: Any) -> Season:
        overrides.setdefault("match_best_of", 2)
        season, self.teams = make_closed_season(
            self.org,
            self.league,
            teams,
            notifications=self.notifications,
            **overrides,
        )
        return season

    def started(self, teams: int = 4, **overrides: Any) -> Season:
        return start_season(self.closed(teams, **overrides))

    def play(self, season: Season) -> None:
        rounds = season.matches.filter(stage="regular").values_list("round", flat=True)
        for round_n in set(rounds):
            complete_round(season, round_n)

    def in_playoffs(self, size: int = 2, **overrides: Any) -> Season:
        season = self.started(playoff_size=size, **overrides)
        self.play(season)
        return transition(season, "playoffs", self.admin)

    def completed(self) -> Season:
        season = self.started(playoff_size=0)
        self.play(season)
        return transition(season, "completed", self.admin)

    def two_divisions(self) -> Season:
        """Every match played, no playoffs."""
        season = self.closed(4, playoff_size=0)
        second = season.divisions.create(name="Second", order=5)
        for team in self.teams[2:]:
            team.division = second
            team.save(update_fields=["division"])
        self.divisions = list(season.divisions.order_by("order", "pk"))
        self.play(start_season(season))
        return season

    def match(self, season: Season) -> SeasonMatch:
        return season.matches.filter(round=1).order_by("stage", "pk")[0]

    def enter(self, match: SeasonMatch, score: str) -> SeasonMatch:
        """``score`` is one letter per game won, or who forfeits."""
        teams = {"a": match.team_a_id, "b": match.team_b_id}
        if score == "double":
            body: dict[str, Any] = {"double_forfeit": True}
        elif score.startswith("forfeit "):
            body = {"forfeit_by": teams[score[-1]]}
        else:
            body = {"games": [{"winner_team_id": teams[letter]} for letter in score]}
        return enter_result(match, self.admin, ResultRequest.model_validate(body))

    def decided(self, score: str = "ab", **overrides: Any) -> SeasonMatch:
        return self.enter(self.match(self.started(**overrides)), score)

    def report_as_a(self, match: SeasonMatch) -> SeasonMatch:
        assert match.team_a is not None
        SeasonMatch.objects.filter(pk=match.pk).update(
            scheduled_at=timezone.now() - timedelta(hours=1)
        )
        game = ReportedGame(winner_team_id=match.team_a.pk)
        return report(match, match.team_a.captain, [game] * 2)

    def notices(self, key: str) -> list[SeasonNotice]:
        return list(SeasonNotice.objects.filter(message_key=key).order_by("pk"))

    def act(self, key: str) -> Season:
        """Do what is posted about; only its season has notices."""
        if key == OPEN:
            season = make_season(self.league, notifications=self.notifications)
            return transition(season, "registration_open", self.admin)
        if key == ROUND:
            return self.started()
        if key == RESULTS:
            return self.decided().season
        return self.in_playoffs() if key == BRACKET else self.completed()

    def sent(self, notice: SeasonNotice) -> ChannelPart:
        plan = plan_notice(notice.pk)
        self.assertEqual(plan.action, "send", plan.reason)
        self.assertIsNone(plan.dm)
        assert plan.channel is not None
        return plan.channel

    def post(self, key: str) -> ChannelPart:
        (notice,) = self.notices(key)
        return self.sent(notice)

    def assert_dropped(self, plan: PlanOut, reason: str = "fact_changed") -> None:
        self.assertEqual((plan.action, plan.reason), ("drop", reason))


def text_of(part: ChannelPart) -> str:
    fields: Any = part.embed.get("fields", [])
    lines = [part.content, str(part.embed["title"]), str(part.embed["description"])]
    return "\n".join([*lines, *(f"{f['name']}: {f['value']}" for f in fields)])


class RecordTests(PostCase):
    def test_nothing_is_recorded_without_a_channel(self) -> None:
        self.notifications = default_notifications()
        for key in POSTS:
            with self.subTest(key=key):
                self.act(key)
                self.assertFalse(
                    SeasonNotice.objects.filter(message_key__in=POSTS).exists()
                )

    def test_each_post_waits_at_most_six_hours(self) -> None:
        for key in POSTS:
            with self.subTest(key=key):
                SeasonNotice.objects.all().delete()
                self.act(key)
                (notice,) = self.notices(key)
                self.assertEqual(notice.channel_state, "pending")
                self.assertAlmostEqual(
                    notice.expires_at - notice.created_at,
                    timedelta(hours=6),
                    delta=timedelta(seconds=5),
                )
                self.assert_dropped(
                    plan_notice(notice.pk, now=notice.expires_at), "expired"
                )

    def test_registration_is_posted_once_per_opening(self) -> None:
        season = self.act(OPEN)
        transition(season, "registration_closed", self.admin)
        transition(season, "registration_open", self.admin)
        facts = [NoticeFacts.model_validate(n.facts) for n in self.notices(OPEN)]
        self.assertEqual([f.reopened for f in facts], [False, True])
        titles = [self.sent(n).embed["title"] for n in self.notices(OPEN)]
        self.assertEqual(titles, ["Registration open", "Registration open again"])

    def test_a_round_robin_schedule_is_one_post(self) -> None:
        season = self.started()
        self.assertEqual(season.matches.values("round").distinct().count(), 3)
        (notice,) = self.notices(ROUND)
        self.assertEqual(notice.key, f"{ROUND}:{season.pk}:1")

    def test_each_swiss_round_is_a_post(self) -> None:
        season = self.started(format="swiss", swiss_rounds=2)
        complete_round(season, 1)
        generate_next_swiss_round(season, self.admin)
        self.assertEqual(
            [n.key for n in self.notices(ROUND)],
            [f"{ROUND}:{season.pk}:{n}" for n in (1, 2)],
        )

    def test_bracket_is_posted_from_the_transition(self) -> None:
        season = self.in_playoffs()
        (notice,) = self.notices(BRACKET)
        self.assertEqual(notice.key, f"{BRACKET}:{season.pk}")

    def test_champion_of_the_bracket(self) -> None:
        season = self.in_playoffs()
        final = self.enter(self.match(season), "bb")
        self.assertEqual(self.notices(CHAMPION), [])
        transition(season, "completed", self.admin)
        (notice,) = self.notices(CHAMPION)
        self.assertEqual(notice.facts, {"champion_id": final.team_b_id})

    def test_champion_of_the_table(self) -> None:
        self.completed()
        self.assertEqual(len(self.notices(CHAMPION)), 1)

    def test_each_division_of_a_season_without_a_final_has_a_winner(self) -> None:
        season = self.two_divisions()
        transition(season, "completed", self.admin)
        notices = self.notices(CHAMPION)
        self.assertEqual(
            [NoticeFacts.model_validate(n.facts).division_id for n in notices],
            [division.pk for division in self.divisions],
        )
        for notice, division in zip(notices, self.divisions, strict=True):
            with self.subTest(division=division.name):
                part = self.sent(notice)
                team = season.teams.get(pk=notice.facts["champion_id"])
                self.assertEqual(team.division_id, division.pk)
                self.assertEqual(
                    part.content, f"{team.name} won {division.name} of {season.name}!"
                )
                self.assertIn(
                    f"Champion of {division.name}: {team.name}",
                    str(part.embed["description"]),
                )
        season.refresh_from_db()
        champion = season_champion(season)
        assert champion is not None
        self.assertEqual(champion.pk, notices[0].facts["champion_id"])

    def test_division_whose_teams_all_withdrew_has_no_winner(self) -> None:
        season = self.two_divisions()
        season.teams.filter(division=self.divisions[1]).update(status="withdrawn")
        transition(season, "completed", self.admin)
        (notice,) = self.notices(CHAMPION)
        self.assertEqual(notice.facts["division_id"], self.divisions[0].pk)

    def test_division_winner_that_changed_is_not_posted(self) -> None:
        season = self.two_divisions()
        transition(season, "completed", self.admin)
        first, second = self.notices(CHAMPION)
        season.teams.filter(pk=second.facts["champion_id"]).update(status="withdrawn")
        self.assert_dropped(plan_notice(second.pk))
        self.sent(first)

    def test_empty_division_does_not_split_the_champion(self) -> None:
        season = self.closed(playoff_size=0)
        season.divisions.create(name="Empty", order=5)
        self.play(start_season(season))
        transition(season, "completed", self.admin)
        (notice,) = self.notices(CHAMPION)
        self.assertEqual(notice.key, f"{CHAMPION}:{season.pk}")
        self.assertNotIn("division_id", notice.facts)

    def test_no_champion_no_post(self) -> None:
        season = self.started(playoff_size=0)
        self.play(season)
        # Every team left its division, so the table is empty.
        season.matches.all().delete()
        season.teams.update(division=None)
        transition(season, "completed", self.admin)
        self.assertEqual(self.notices(CHAMPION), [])


class ResultRecordTests(PostCase):
    def facts(self) -> list[NoticeFacts]:
        return [NoticeFacts.model_validate(n.facts) for n in self.notices(RESULTS)]

    def test_entered_results(self) -> None:
        for score, wins, winner, forfeit in (
            ("aa", (2, 0), "a", False),
            ("ab", (1, 1), None, False),
            ("forfeit a", (0, 1), "b", True),
            ("double", (0, 0), None, True),
        ):
            with self.subTest(score=score):
                SeasonNotice.objects.all().delete()
                match = self.decided(score)
                (notice,) = self.notices(RESULTS)
                (facts,) = self.facts()
                if score == "forfeit a":
                    wins = (0, match.team_b_wins)
                self.assertEqual(
                    facts,
                    NoticeFacts(
                        match_id=match.pk,
                        winner_id=winner and getattr(match, f"team_{winner}_id"),
                        team_a_wins=wins[0],
                        team_b_wins=wins[1],
                        forfeit=forfeit,
                        corrected=False,
                    ),
                )
                self.assertTrue(notice.key.startswith(f"{RESULTS}:{match.pk}:"))

    def test_confirmed_report_is_posted_and_the_report_is_not(self) -> None:
        match = self.report_as_a(self.match(self.started()))
        self.assertEqual(self.facts(), [])
        confirm(match, self.admin)
        self.assertEqual(len(self.facts()), 1)

    def test_rejected_report_is_not_a_result(self) -> None:
        reject_report(self.report_as_a(self.match(self.started())), self.admin)
        self.assertEqual(self.facts(), [])

    def test_withdrawals_are_not_posted(self) -> None:
        withdraw_team(self.match(self.started()).team_a, self.admin)
        withdraw_team(self.match(self.in_playoffs()).team_a, self.admin)
        self.assertTrue(
            SeasonMatch.objects.filter(stage="playoff", status="forfeit").exists()
        )
        self.assertEqual(self.facts(), [])

    def test_correction_that_changes_nothing(self) -> None:
        for score, same in (("ab", "ba"), ("forfeit a", "forfeit a")):
            with self.subTest(score=score):
                SeasonNotice.objects.all().delete()
                match = self.decided(score)
                self.enter(match, same)
                self.assertEqual(self.post(RESULTS).embed["title"], "Result")

    def test_changed_correction_replaces_a_waiting_post(self) -> None:
        for before, after in (
            ("aa", "ab"),
            ("aa", "forfeit b"),
            ("forfeit a", "forfeit b"),
            ("ab", "double"),
        ):
            with self.subTest(before=before, after=after):
                SeasonNotice.objects.all().delete()
                match = self.decided(before)
                self.enter(match, after)
                first, second = self.notices(RESULTS)
                self.assert_dropped(plan_notice(first.pk))
                self.assertEqual(self.sent(second).embed["title"], "Result corrected")


class RecheckTests(PostCase):
    def test_every_post_is_sent_while_it_holds(self) -> None:
        for key in POSTS:
            with self.subTest(key=key):
                SeasonNotice.objects.all().delete()
                season = self.act(key)
                part = self.post(key)
                self.assertEqual((part.channel_id, part.guild_id), (CHANNEL, GUILD))
                self.assertIn(f"/seasons/{season.pk}/", str(part.components))

    def assert_drops(self, key: str, **fields: Any) -> None:
        SeasonNotice.objects.all().delete()
        season = self.act(key)
        Season.objects.filter(pk=season.pk).update(**fields)
        (notice,) = self.notices(key)
        self.assert_dropped(plan_notice(notice.pk))

    def test_season_that_moved_on(self) -> None:
        past = timezone.now() - timedelta(minutes=1)
        for key, fields in (
            (OPEN, {"status": "registration_closed"}),
            (OPEN, {"status": "cancelled"}),
            (OPEN, {"registration_closes_at": past}),
            (OPEN, {"roster_lock_at": past}),
            (ROUND, {"status": "cancelled"}),
            (BRACKET, {"status": "cancelled"}),
            (CHAMPION, {"status": "playoffs"}),
            (CHAMPION, {"status": "cancelled"}),
        ):
            with self.subTest(key=key, **fields):
                self.assert_drops(key, **fields)

    def test_matches_that_no_longer_exist(self) -> None:
        for key, stage in ((ROUND, "regular"), (BRACKET, "playoff")):
            with self.subTest(key=key):
                SeasonNotice.objects.all().delete()
                season = self.act(key)
                season.matches.filter(stage=stage).delete()
                (notice,) = self.notices(key)
                self.assert_dropped(plan_notice(notice.pk))

    def test_another_champion(self) -> None:
        season = self.in_playoffs()
        final = self.enter(self.match(season), "aa")
        transition(season, "completed", self.admin)
        SeasonMatch.objects.filter(pk=final.pk).update(winner=final.team_b)
        (notice,) = self.notices(CHAMPION)
        self.assert_dropped(plan_notice(notice.pk))

    def test_result_that_changed(self) -> None:
        for name, fields in (
            ("score", {"team_a_wins": 0}),
            ("winner", {"winner": None}),
            ("forfeit", {"status": "forfeit"}),
            ("undecided", {"status": "scheduled"}),
            ("cancelled", {"status": "cancelled"}),
        ):
            with self.subTest(name):
                SeasonNotice.objects.all().delete()
                match = self.decided("aa")
                SeasonMatch.objects.filter(pk=match.pk).update(**fields)
                (notice,) = self.notices(RESULTS)
                self.assert_dropped(plan_notice(notice.pk))


class ContentTests(PostCase):
    def versus(self, match: SeasonMatch) -> str:
        assert match.team_a is not None and match.team_b is not None
        return f"{match.team_a.name} vs {match.team_b.name}"

    def hide(self, team: SeasonTeam | None) -> str:
        """A withdrawn team that was never approved is not public."""
        assert team is not None
        SeasonTeam.objects.filter(pk=team.pk).update(
            status="withdrawn", approved_at=None, name="Hidden Five"
        )
        return "Hidden Five"

    def test_registration(self) -> None:
        closes = timezone.now() + timedelta(days=7)
        self.custom(OPEN, "Join {season} before {registration_closes}!")
        season = make_season(
            self.league,
            notifications=self.notifications,
            registration_closes_at=closes,
            roster_min=5,
            roster_max=7,
            format="swiss",
            swiss_rounds=5,
            match_best_of=2,
        )
        transition(season, "registration_open", self.admin)
        part = self.post(OPEN)
        when = f"<t:{int(closes.timestamp())}:F>"
        self.assertEqual(part.content, f"Join {season.name} before {when}!")
        self.assertEqual(
            part.embed["fields"],
            [
                {"name": "Registration closes", "value": when, "inline": False},
                {"name": "Rosters", "value": "5 to 7 players", "inline": False},
                {"name": "Format", "value": "Swiss, 5 rounds, Bo2", "inline": False},
            ],
        )
        self.assertIn("/overview", str(part.components))

    def test_round_lists_its_pairings(self) -> None:
        season = self.started(5)
        text = text_of(self.post(ROUND))
        for match in season.matches.filter(round=1):
            if match.team_b is None:
                self.assertIn(f"{match.team_a.name} has a bye", text)
            else:
                self.assertIn(self.versus(match), text)

    def test_bracket_lists_its_first_round(self) -> None:
        season = self.in_playoffs(4)
        part = self.post(BRACKET)
        text = text_of(part)
        for match in season.matches.filter(stage="playoff", round=1):
            self.assertIn(self.versus(match), text)
        self.assertIn("Semifinals", text)
        self.assertIn("/playoffs", str(part.components))

    def test_result_placeholder(self) -> None:
        self.custom(RESULTS, "{match} in {round}: {result}")
        for score, expected in (
            ("aa", "{a} 2 – 0 {b}"),
            ("ab", "1 – 1 draw"),
            ("forfeit a", "{b} win by forfeit"),
            ("double", "double forfeit"),
        ):
            with self.subTest(score=score):
                SeasonNotice.objects.all().delete()
                match = self.decided(score)
                assert match.team_a is not None and match.team_b is not None
                names = {"a": match.team_a.name, "b": match.team_b.name}
                part = self.post(RESULTS)
                result = expected.format(**names)
                self.assertEqual(
                    part.content, f"{self.versus(match)} in Week 1: {result}"
                )
                self.assertIn(result, str(part.embed["description"]))

    def test_champion_is_named(self) -> None:
        self.custom(CHAMPION, "{champion} take {season}")
        season = self.in_playoffs()
        final = self.enter(self.match(season), "aa")
        transition(season, "completed", self.admin)
        part = self.post(CHAMPION)
        assert final.team_a is not None
        self.assertEqual(part.content, f"{final.team_a.name} take {season.name}")
        self.assertIn(final.team_a.name, str(part.embed["description"]))

    def test_no_player_is_named(self) -> None:
        for key in POSTS:
            with self.subTest(key=key):
                SeasonNotice.objects.all().delete()
                season = self.act(key)
                part = self.post(key)
                text = part.model_dump_json()
                for team in season.teams.all():
                    self.assertNotIn(team.captain.username, text)

    def test_hidden_teams_are_not_named(self) -> None:
        season = self.started(4)
        name = self.hide(self.match(season).team_a)
        self.assertNotIn(name, self.post(ROUND).model_dump_json())

        season = self.in_playoffs(4)
        name = self.hide(self.match(season).team_a)
        part = self.sent(self.notices(BRACKET)[-1])
        self.assertNotIn(name, part.model_dump_json())

        self.hide(self.decided().team_b)
        self.assert_dropped(plan_notice(self.notices(RESULTS)[-1].pk))

        season = self.completed()
        notice = self.notices(CHAMPION)[-1]
        self.hide(season.teams.get(pk=notice.facts["champion_id"]))
        self.assert_dropped(plan_notice(notice.pk))

    def test_no_dispute_or_rejection_reason(self) -> None:
        match = self.report_as_a(self.match(self.started()))
        assert match.team_b is not None
        respond_report(match, match.team_b.captain, False, "They cheated")
        season = confirm(match, self.admin).season
        season.teams.update(status_reason="Smurf account")
        text = self.post(RESULTS).model_dump_json()
        self.assertNotIn("cheated", text)
        self.assertNotIn("Smurf", text)

    def test_names_cannot_ping_or_format(self) -> None:
        match = self.decided("aa")
        SeasonTeam.objects.filter(pk=match.team_a_id).update(
            name="@everyone **x** [a](https://b.c)"
        )
        text = self.post(RESULTS).model_dump_json()
        for bad in ("@everyone", " **x**", "https://b.c"):
            self.assertNotIn(bad, text)

    def test_longest_post_fits(self) -> None:
        season = self.closed(32, format="swiss", swiss_rounds=5, name="*" * 100)
        for team in season.teams.all():
            team.name = f"{team.pk:*>64}"
            team.save(update_fields=["name"])
        start_season(season)
        embed: Any = self.post(ROUND).embed
        self.assertLessEqual(len(embed["title"]), 256)
        self.assertLessEqual(len(embed["description"]), 4096)
        for field in embed["fields"]:
            self.assertLessEqual(len(field["value"]), 1024)
        listed = embed["fields"][0]["value"].splitlines()
        more = re.fullmatch(r"and (\d+) more", listed[-1])
        assert more is not None
        self.assertEqual(len(listed) - 1 + int(more[1]), 16)


class CatalogTests(PostCase):
    def test_posts_have_a_channel_and_no_dm_options(self) -> None:
        for spec in CATALOG:
            if spec.key in POSTS:
                with self.subTest(key=spec.key):
                    self.assertEqual(spec.options, ("channel", "role", "text"))
                    self.assertEqual(spec.expires_after, timedelta(hours=6))
