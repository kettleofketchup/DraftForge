import re
from datetime import timedelta

from django.test import SimpleTestCase, override_settings

from notifications.policy import update_policy
from notifications.registry import GroupKey
from seasons.models import Season
from seasons.notices.facts import current_situation
from seasons.notices.render import MUTE_FOOTER, Rendered, clip, render
from seasons.notices.schemas import NoticeFacts
from seasons.tests.test_notice_plan import (
    APPROVED,
    PROPOSED,
    REJECTED,
    REVIEW,
    NoticeCase,
)

HOSTILE: tuple[str, ...] = (
    "@everyone",
    "@here",
    "<@123456789012345678>",
    "<@123>",
    "<#1>",
    "</cmd:1>",
    "**b**",
    "__u__",
    "[x](https://evil.test)",
    "[a] [x](https://evil.test)",
    "https://evil.test",
    "discord.gg/abc",
    "first\n# two",
)
WORKING = re.compile(
    r"@everyone|@here|<@|<#|</|(?<!\\)[*_\[\]]|://evil|discord\.gg/|\n#|first\n"
)


@override_settings(SITE_URL="https://df.test/")
class RenderTests(NoticeCase):
    def render(self, key: str, text: str = "", *, mutable: bool = False) -> Rendered:
        if key in (APPROVED, REJECTED):
            notice = self.decision(key)
        else:
            _, notice = self.review() if key == REVIEW else self.proposed()
        season = Season.objects.select_related("league").get(pk=self.season.pk)
        situation = current_situation(
            key, season, NoticeFacts.model_validate(notice.facts), self.now
        )
        assert situation is not None
        rendered = render(key, situation, text, mutable=mutable)
        if situation.match is not None:
            situation.match.delete()
        return rendered

    def name_everything(self, value: str) -> None:
        for team in (self.a, self.b):
            self.set_team(team, name=value[:64], status_reason=value)
            # Same-named active teams are not allowed.
            value = f"{value} "
        Season.objects.filter(pk=self.season.pk).update(name=value.strip())

    def button(self, rendered: Rendered) -> dict[str, object]:
        (row,) = rendered.components
        (button,) = row["components"]  # type: ignore[misc]
        return button

    def test_default_sentence_facts_and_link(self) -> None:
        self.set_team(self.a, name="Storm", status_reason="Roster too small")
        self.set_team(self.b, name="Night")
        Season.objects.filter(pk=self.season.pk).update(name="Spring")
        league = self.league.name
        now = int((self.now + timedelta(days=1)).timestamp())
        new = int((self.now + timedelta(days=2)).timestamp())
        for key, tab, text in (
            (
                APPROVED,
                "teams",
                "Your team Storm was approved for Spring.\n\n"
                f"Spring · {league}\nStorm: approved",
            ),
            (
                REJECTED,
                "teams",
                "Your team Storm was not accepted into Spring.\n\n"
                f"Spring · {league}\nStorm: not accepted\nReason: Roster too small",
            ),
            (
                REVIEW,
                "schedule",
                "Storm reported a result for your match against them.\n\n"
                "Spring · Week 1\nStorm 2 – 0 Night\n"
                "Agree with it or dispute it on the season page.",
            ),
            (
                PROPOSED,
                "schedule",
                "Storm proposed a new time for your match against them.\n\n"
                f"Spring · Week 1\nStorm vs Night\nCurrent time: <t:{now}:F>\n"
                f"Proposed time: <t:{new}:F>\n"
                "Accept or decline it on the season page.",
            ),
        ):
            with self.subTest(key=key):
                self.set_team(self.a, status="approved")
                rendered = self.render(key)
                self.assertEqual(rendered.content, text)
                button = self.button(rendered)
                self.assertEqual((button["type"], button["style"]), (2, 5))
                self.assertEqual(
                    button["url"],
                    f"https://df.test/leagues/{self.league.pk}"
                    f"/seasons/{self.season.pk}/{tab}",
                )

    def test_playoff_match_names_its_round_and_links_to_the_bracket(self) -> None:
        match, notice = self.review()
        self.set_match(match, stage="playoff", round=2)
        for size, name in ((4, "Final"), (8, "Semifinals")):
            Season.objects.filter(pk=self.season.pk).update(playoff_size=size)
            notice.status, notice.lease_until, notice.attempts = "pending", None, 0
            notice.save()
            plan = self.plan(notice)
            assert plan.dm is not None
            self.assertIn(f" · {name}\n", plan.dm.content)
            self.assertIn("/playoffs", str(plan.dm.components))

    def test_hostile_names_and_reason_do_nothing(self) -> None:
        for value in HOSTILE:
            for key in (APPROVED, REJECTED, REVIEW, PROPOSED):
                with self.subTest(value=value, key=key):
                    self.set_team(self.a, status="approved")
                    self.name_everything(value)
                    text = "{season} {league} {team}" if key == APPROVED else ""
                    content = self.render(key, text).content
                    self.assertNotRegex(content, WORKING)

    def test_name_cannot_complete_a_mention_from_the_text(self) -> None:
        for text, name in (
            ("<{team}", "#123456789012345678>"),
            ("<{team}", "@123456789012345678>"),
            ("<{team}", "/cmd:1>"),
            ("@{team}", "everyone"),
        ):
            with self.subTest(text=text, name=name):
                self.set_team(self.a, name=name)
                self.assertNotRegex(self.render(APPROVED, text).content, WORKING)

    def test_custom_text_keeps_visible_links_only(self) -> None:
        url = "https://df.events/a_b_c"
        content = self.render(APPROVED, f"Rules: {url}\nSee you!").content
        self.assertTrue(content.startswith(f"Rules: {url}\nSee you!\n\n"))
        for text in (
            "[x](https://evil.test)",
            "[a] [x](https://evil.test)",
            "[{team}](https://evil.test)",
        ):
            with self.subTest(text=text):
                content = self.render(APPROVED, text).content
                self.assertNotRegex(content, r"(?<!\\)\]\(")

    def test_placeholders_are_filled_once(self) -> None:
        self.set_team(self.a, name="{season}")
        content = self.render(APPROVED, "{team} in {season} _now_").content
        self.assertTrue(
            content.startswith(f"{{season}} in {self.season} \\_now\\_\n"), content
        )
        content = self.render(PROPOSED, "{match_time} {old_time} {new_time}").content
        self.assertRegex(content, r"^<t:\d+:F> <t:\d+:F> <t:\d+:F>\n")

    def test_long_text_is_clipped_and_keeps_the_facts(self) -> None:
        self.set_team(self.a, name="_" * 64)
        self.set_team(self.b, name="*" * 64)
        rendered = self.render(REVIEW, "{match}" * 70)
        self.assertLessEqual(len(rendered.content), 2000)
        self.assertIn("…\n\n", rendered.content)
        self.assertIn(" 2 – 0 ", rendered.content)
        self.assertTrue(self.button(rendered)["url"])

    def test_reason_is_clipped(self) -> None:
        self.set_team(self.a, status_reason="x" * 500)
        content = self.render(REJECTED).content
        self.assertIn(f"Reason: {'x' * 299}…", content)
        self.assertNotIn("x" * 300, content)
        self.set_team(self.a, status_reason="")
        self.assertNotIn("Reason", self.render(REJECTED).content)

    def test_mute_footer_follows_the_organization_policy(self) -> None:
        notice = self.decision()
        plan = self.plan(notice)
        assert plan.dm is not None
        self.assertNotIn(MUTE_FOOTER, plan.dm.content)
        update_policy(
            self.org, actor=None, opt_out_groups=[GroupKey.SEASON_ACTIONS.value]
        )
        plan = self.plan(self.decision())
        assert plan.dm is not None
        self.assertTrue(plan.dm.content.endswith(f"\n\n{MUTE_FOOTER}"))


class ClipTests(SimpleTestCase):
    def test_never_leaves_half_a_token(self) -> None:
        self.assertEqual(clip("short", 10), "short")
        self.assertEqual(clip("abc \\*def", 6), "abc…")
        self.assertEqual(clip("at <t:1234567890:F> ok", 12), "at…")
        self.assertEqual(clip("go https://df.events/rules now", 15), "go…")
        self.assertEqual(clip("anything", 0), "")
