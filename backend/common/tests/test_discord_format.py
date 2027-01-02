"""plain_text: user text shown in Discord messages carries no working markup."""

import re

from django.test import SimpleTestCase

from common.discord_format import plain_text
from discordbot.refusals import _safe

_LIVE = r"(?<!\\)(?:\\\\)*"
_MASKED_LINK = re.compile(rf"{_LIVE}\[.*?{_LIVE}\]\(", re.DOTALL)

MASKED_LINKS = (
    "[x](https://evil.test)",
    "[a] [x](https://evil.test)",
    "https://a.b/[x](https://evil.test)",
    r"\[x\](https://evil.test)",
    r"https://a.b/\[x https://a.b/\](https://evil.test)",
    "[x\x00](https://evil.test)",
)


class PlainTextTest(SimpleTestCase):
    def test_breaks_mentions(self) -> None:
        for value, live in (
            ("@everyone", "@everyone"),
            ("@here", "@here"),
            ("@\x00everyone", "@everyone"),
            ("<@123>", "<@"),
            ("<@&123>", "<@"),
            ("<#1>", "<#"),
            ("</cmd:1>", "</"),
            ("<:pog:1>", "<:"),
            ("<\x00@123>", "<@"),
        ):
            for keep_urls in (False, True):
                with self.subTest(value=value, keep_urls=keep_urls):
                    self.assertNotIn(live, plain_text(value, keep_urls=keep_urls))

    def test_breaks_every_angle_bracket_form(self) -> None:
        for value in (
            "<t:1893456000>",
            "<t:1893456000:F>",
            "<a:pog:123456789012345678>",
            "<id:customize>",
            "<id:guide>",
            "<sound:0:123456789012345678>",
            "<mailto:x@evil.test>",
            "<x@evil.test>",
            "<+15551234567>",
            "<\x00t:1:F>",
            "<<t:1:F>",
            "https://df.events/<t:1:F>",
        ):
            for keep_urls in (False, True):
                with self.subTest(value=value, keep_urls=keep_urls):
                    text = plain_text(value, keep_urls=keep_urls)
                    self.assertNotRegex(text, "<(?!\u200b)")

    def test_breaks_a_mention_inside_a_kept_url(self) -> None:
        text = plain_text("https://df.events/@everyone", keep_urls=True)
        self.assertNotIn("@everyone", text)

    def test_escapes_markdown(self) -> None:
        for value, expected in (
            ("**b**", r"\*\*b\*\*"),
            ("a_b", r"a\_b"),
            ("# Title", r"\# Title"),
            ("> quote", r"\> quote"),
            ("[TAG] - Name", r"\[TAG\] - Name"),
            (r"a\b", r"a\\b"),
        ):
            with self.subTest(value=value):
                self.assertEqual(plain_text(value), expected)

    def test_no_masked_link_survives(self) -> None:
        for value in MASKED_LINKS:
            for keep_urls in (False, True):
                with self.subTest(value=value, keep_urls=keep_urls):
                    self.assertNotRegex(
                        plain_text(value, keep_urls=keep_urls), _MASKED_LINK
                    )

    def test_breaks_links_by_default(self) -> None:
        for value, live in (
            ("https://evil.test", "://"),
            ("HTTP://evil.test", "://"),
            ("discord.gg/abc", "discord.gg/"),
            ("Discord.GG/abc", "Discord.GG/"),
            ("discord.com/invite/abc", "discord.com/invite/"),
        ):
            with self.subTest(value=value):
                self.assertNotIn(live, plain_text(value))

    def test_keeps_urls_when_asked(self) -> None:
        url = "https://df.events/a_b_c"
        self.assertEqual(plain_text(url, keep_urls=True), url)
        self.assertEqual(
            plain_text(f"_see_ {url} - or <{url}>", keep_urls=True),
            rf"\_see\_ {url} - or <{url}>",
        )

    def test_line_breaks(self) -> None:
        self.assertEqual(plain_text(" a\r\nb\n\n c\u2028d "), "a b c d")
        self.assertEqual(plain_text("a\n# b", single_line=False), "a\n\\# b")

    def test_refusal_text_forms_no_masked_link(self) -> None:
        for value in MASKED_LINKS:
            with self.subTest(value=value):
                self.assertNotRegex(_safe(value), _MASKED_LINK)
