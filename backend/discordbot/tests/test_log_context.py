"""Unit tests for discord_log_context CM and InteractionContext."""

from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import MagicMock

from structlog.contextvars import clear_contextvars, get_contextvars
from structlog.testing import capture_logs


class InteractionContextTests(TestCase):
    def test_starts_empty(self):
        from discordbot.log_context import InteractionContext

        ctx = InteractionContext()
        self.assertIsNone(ctx.outcome)
        self.assertEqual(ctx.extra, {})

    def test_set_outcome_overwrites(self):
        from discordbot.log_context import InteractionContext

        ctx = InteractionContext()
        ctx.set_outcome("signed_up")
        ctx.set_outcome("error")
        self.assertEqual(ctx.outcome, "error")

    def test_add_merges_kwargs(self):
        from discordbot.log_context import InteractionContext

        ctx = InteractionContext()
        ctx.add(signup_id=42)
        ctx.add(signup_status="confirmed")
        self.assertEqual(ctx.extra, {"signup_id": 42, "signup_status": "confirmed"})


class TagsAndIdsTests(TestCase):
    def test_resolve_tags_known_prefixes(self):
        from discordbot.log_context import resolve_tags

        signup_prefixes = [
            "event_signup:42",
            "event_notify:42",
            "event_tentative:42",
            "event_decline:42",
            "signup_friend_id:42",
            "signup_rank_status:42",
            "pos_select_1:42",
            "pos_confirm:42",
            "rank_medal:42",
            "rank_star:7:Herald",
            "bcup_tier:42",
            "screenshot_upload:42:rank",
            "screenshot_file:42:rank",
        ]
        for cid in signup_prefixes:
            self.assertEqual(resolve_tags(cid), ["events", "signup"], cid)

    def test_resolve_tags_unknown_returns_empty(self):
        from discordbot.log_context import resolve_tags

        self.assertEqual(resolve_tags("unknown_prefix:99"), [])
        self.assertEqual(resolve_tags(None), [])
        self.assertEqual(resolve_tags(""), [])

    def test_prefix_set_derived_from_codecs(self):
        # #268: log_context derives its prefixes from custom_ids (one source).
        from discordbot.custom_ids import SIGNUP_TAG_PREFIXES
        from discordbot.log_context import _SIGNUP_TAG_PREFIXES

        self.assertEqual(_SIGNUP_TAG_PREFIXES, SIGNUP_TAG_PREFIXES)

    def test_pos_select_slot_normalizes_to_bare_prefix(self):
        # Runtime guard: pos_select_<slot> must still resolve to the signup tags
        # even though the codec prefix is the bare "pos_select".
        from discordbot.log_context import _prefix, resolve_tags

        self.assertEqual(_prefix("pos_select_3:7"), "pos_select")
        self.assertEqual(resolve_tags("pos_select_2:42"), ["events", "signup"])

    def test_deadlock_date_prefix_resolves(self):
        from discordbot.log_context import resolve_tags

        self.assertEqual(resolve_tags("signup_deadlock_date:42"), ["events", "signup"])

    def test_tags_csv_helper(self):
        from discordbot.log_context import tags_csv

        self.assertEqual(tags_csv(["events", "signup"]), "events,signup")
        self.assertEqual(tags_csv([]), "")
        self.assertEqual(tags_csv(["one"]), "one")

    def test_parse_event_id(self):
        from discordbot.log_context import parse_event_id

        self.assertEqual(parse_event_id("event_signup:42"), 42)
        self.assertEqual(parse_event_id("rank_star:7:Herald"), 7)
        self.assertEqual(parse_event_id("screenshot_upload:99:rank"), 99)
        self.assertIsNone(parse_event_id("no_colon"))
        self.assertIsNone(parse_event_id("bad:notanumber"))
        self.assertIsNone(parse_event_id(None))

    def test_span_name(self):
        from discordbot.log_context import span_name

        self.assertEqual(
            span_name("event_signup:42"), "discord.interaction.event_signup"
        )
        self.assertEqual(
            span_name("rank_star:7:Herald"), "discord.interaction.rank_star"
        )
        self.assertEqual(span_name(None), "discord.interaction.unknown")
        self.assertEqual(span_name(""), "discord.interaction.unknown")


def _mock_interaction(
    *,
    interaction_id: int = 12345,
    user_id: int = 67890,
    username: str = "testuser",
    channel_id: int = 111,
    guild_id: int | None = 222,
    interaction_type: str = "component",
    custom_id: str = "event_signup:42",
) -> MagicMock:
    """Build a discord.Interaction-like mock."""
    interaction = MagicMock()
    interaction.id = interaction_id
    interaction.user.id = user_id
    interaction.user.name = username
    interaction.channel_id = channel_id
    interaction.guild_id = guild_id
    # Fresh MagicMock for .type so .name assignment isn't shadowed by Mock's name arg
    interaction.type = MagicMock()
    interaction.type.name = interaction_type
    interaction.data = {"custom_id": custom_id}
    return interaction


class DiscordLogContextTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        clear_contextvars()

    async def asyncTearDown(self):
        clear_contextvars()

    async def test_binds_all_contextvars_on_entry(self):
        from discordbot.log_context import discord_log_context

        interaction = _mock_interaction()
        captured: dict | None = None

        async with discord_log_context(interaction, custom_id="event_signup:42"):
            captured = dict(get_contextvars())

        self.assertEqual(captured["interaction_id"], "12345")
        self.assertEqual(captured["discord_user_id"], "67890")
        self.assertEqual(captured["discord_username"], "testuser")
        self.assertEqual(captured["channel_id"], "111")
        self.assertEqual(captured["guild_id"], "222")
        self.assertEqual(captured["custom_id"], "event_signup:42")
        self.assertEqual(captured["event_id"], 42)
        self.assertEqual(captured["tags"], ["events", "signup"])
        self.assertEqual(captured["tags_csv"], "events,signup")
        self.assertEqual(captured["system"], "discord")
        self.assertEqual(captured["subsystem"], "interaction")
        self.assertEqual(captured["interaction_type"], "component")

    async def test_clears_contextvars_on_exit(self):
        from discordbot.log_context import discord_log_context

        async with discord_log_context(
            _mock_interaction(), custom_id="event_signup:42"
        ):
            pass
        self.assertEqual(get_contextvars(), {})

    async def test_bookend_logs_carry_identity_explicitly(self):
        """Bookend logs MUST pass identity as kwargs so capture_logs sees them."""
        from discordbot.log_context import discord_log_context

        with capture_logs() as logs:
            async with discord_log_context(
                _mock_interaction(), custom_id="event_signup:42"
            ) as ctx:
                ctx.set_outcome("signed_up")
                ctx.add(signup_id=99)

        started = next(log for log in logs if log["event"] == "interaction_started")
        self.assertEqual(started["interaction_id"], "12345")
        self.assertEqual(started["discord_user_id"], "67890")
        self.assertEqual(started["event_id"], 42)
        self.assertEqual(started["tags_csv"], "events,signup")

        finished = next(log for log in logs if log["event"] == "interaction_finished")
        self.assertEqual(finished["interaction_id"], "12345")
        self.assertEqual(finished["outcome"], "signed_up")
        self.assertEqual(finished["signup_id"], 99)
        self.assertEqual(finished["tags_csv"], "events,signup")

    async def test_outcome_defaults_to_ok(self):
        from discordbot.log_context import discord_log_context

        with capture_logs() as logs:
            async with discord_log_context(
                _mock_interaction(), custom_id="event_signup:42"
            ):
                pass

        finished = [log for log in logs if log["event"] == "interaction_finished"]
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0]["outcome"], "ok")

    async def test_explicit_event_id_and_tags_override_derivation(self):
        from discordbot.log_context import discord_log_context

        async with discord_log_context(
            _mock_interaction(),
            custom_id="unknown_prefix:1",
            event_id=999,
            tags=["custom", "override"],
        ):
            ctx_vars = dict(get_contextvars())

        self.assertEqual(ctx_vars["event_id"], 999)
        self.assertEqual(ctx_vars["tags"], ["custom", "override"])
        self.assertEqual(ctx_vars["tags_csv"], "custom,override")

    async def test_interaction_id_none_dropped_not_bound_as_null(self):
        """If interaction.id resolves to None (shouldn't happen but defensively),
        contextvar should not be set to a null string."""
        from discordbot.log_context import discord_log_context

        interaction = _mock_interaction()
        # interaction_id always resolves from interaction.id which is always present,
        # but guild_id can legitimately be None (DM context) — assert None stays None
        interaction.guild_id = None
        interaction.channel_id = None

        async with discord_log_context(interaction, custom_id="event_signup:42"):
            ctx_vars = dict(get_contextvars())

        self.assertIsNone(ctx_vars["guild_id"])
        self.assertIsNone(ctx_vars["channel_id"])
        # And the bookend log lines should still emit without crashing

    async def test_logs_interaction_failed_on_exception_and_reraises(self):
        from discordbot.log_context import discord_log_context

        with capture_logs() as logs:
            with self.assertRaises(ValueError):
                async with discord_log_context(
                    _mock_interaction(), custom_id="event_signup:42"
                ) as ctx:
                    ctx.add(signup_id=99)
                    raise ValueError("boom")

        failed = [log for log in logs if log["event"] == "interaction_failed"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["error"], "boom")
        self.assertEqual(failed[0]["error_type"], "ValueError")
        self.assertEqual(failed[0]["log_level"], "error")
        self.assertEqual(failed[0]["signup_id"], 99)
        self.assertEqual(failed[0]["interaction_id"], "12345")

    async def test_does_not_emit_interaction_finished_on_exception(self):
        from discordbot.log_context import discord_log_context

        with capture_logs() as logs:
            with self.assertRaises(ValueError):
                async with discord_log_context(
                    _mock_interaction(), custom_id="event_signup:42"
                ):
                    raise ValueError("boom")

        finished = [log for log in logs if log["event"] == "interaction_finished"]
        self.assertEqual(finished, [])

    async def test_clears_contextvars_even_on_exception(self):
        from discordbot.log_context import discord_log_context

        with self.assertRaises(ValueError):
            async with discord_log_context(
                _mock_interaction(), custom_id="event_signup:42"
            ):
                raise ValueError("boom")

        self.assertEqual(get_contextvars(), {})


class DiscordLogContextSpanTests(IsolatedAsyncioTestCase):
    """Span attribute tests using a SimpleSpanProcessor on the existing TracerProvider.

    We do NOT call set_tracer_provider — that's set-once and would fail in CI.
    We attach a SimpleSpanProcessor to whatever provider already exists.
    """

    async def asyncSetUp(self):
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
            InMemorySpanExporter,
        )

        clear_contextvars()
        self.exporter = InMemorySpanExporter()
        provider = trace.get_tracer_provider()
        # If the existing provider is a NoOp (tests run without OTel init),
        # install a real SDK provider once.
        if not isinstance(provider, TracerProvider):
            try:
                trace.set_tracer_provider(TracerProvider())
                provider = trace.get_tracer_provider()
            except Exception:
                pass  # set_tracer_provider is set-once; ignore subsequent attempts
        provider = trace.get_tracer_provider()
        self.processor = SimpleSpanProcessor(self.exporter)
        if hasattr(provider, "add_span_processor"):
            provider.add_span_processor(self.processor)
            self._installed = True
        else:
            self.skipTest("No SDK TracerProvider available for span capture")

    async def asyncTearDown(self):
        clear_contextvars()
        self.exporter.clear()
        # SimpleSpanProcessor doesn't expose a "remove" — leave it; subsequent tests
        # clear the exporter in asyncSetUp.

    async def test_opens_span_with_all_attributes(self):
        from discordbot.log_context import discord_log_context

        async with discord_log_context(
            _mock_interaction(), custom_id="event_signup:42"
        ):
            pass

        spans = self.exporter.get_finished_spans()
        # There may be other spans in the test session; filter by name
        ours = [s for s in spans if s.name == "discord.interaction.event_signup"]
        self.assertEqual(len(ours), 1)
        span = ours[0]
        attrs = dict(span.attributes)
        self.assertEqual(attrs["interaction_id"], "12345")
        self.assertEqual(attrs["discord.user_id"], "67890")
        self.assertEqual(attrs["discord.username"], "testuser")
        self.assertEqual(attrs["event_id"], 42)
        self.assertEqual(attrs["custom_id"], "event_signup:42")
        self.assertEqual(attrs["channel_id"], "111")
        self.assertEqual(attrs["guild_id"], "222")
        self.assertEqual(attrs["interaction_type"], "component")
        self.assertEqual(attrs["system"], "discord")
        self.assertEqual(attrs["subsystem"], "interaction")
        self.assertEqual(attrs["tags_csv"], "events,signup")

    async def test_marks_span_error_on_exception(self):
        from opentelemetry.trace import StatusCode

        from discordbot.log_context import discord_log_context

        with self.assertRaises(ValueError):
            async with discord_log_context(
                _mock_interaction(), custom_id="event_signup:42"
            ):
                raise ValueError("boom")

        ours = [
            s
            for s in self.exporter.get_finished_spans()
            if s.name == "discord.interaction.event_signup"
        ]
        self.assertEqual(len(ours), 1)
        self.assertEqual(ours[0].status.status_code, StatusCode.ERROR)
