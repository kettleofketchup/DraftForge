from datetime import UTC, datetime
from typing import Any
from unittest import IsolatedAsyncioTestCase

import discord
from django.test import override_settings

from discordbot.refusals import (
    PENDING_TITLE,
    REFUSAL_TITLE,
    build_fix_view,
    build_pending_embed,
    build_refusal_embed,
)
from events.eligibility_contract.schemas import EventPresentation, ReasonPayload

SITE = "https://site.example"
EVENT = EventPresentation(event_id=7, title="Friday Inhouse", url=f"{SITE}/events/7")
CHANNEL = "123456789012345678"
GUILD = "876543210987654321"
HOST_ID = "223456789012345678"


def reason(code: str = "mmr_unverified", **overrides: Any) -> ReasonPayload:
    data: dict[str, Any] = {
        "code": code,
        "severity": "needs_approval",
        "rule": "require-mmr-verified",
        "message": "This event requires staff-verified MMR.",
    }
    data.update(overrides)
    return ReasonPayload.model_validate(data)


def ticket(url: str | None = None) -> dict[str, Any]:
    return {
        "kind": "open_ticket",
        "url": url,
        "label": "Rank help",
        "channel_id": CHANNEL,
    }


def host(**overrides: Any) -> dict[str, Any]:
    return {
        "kind": "contact_host",
        "url": f"{SITE}/user/3",
        "label": "Ask an event host",
        "user_id": 3,
        "discord_user_id": HOST_ID,
        **overrides,
    }


def text(embed: discord.Embed) -> str:
    return "\n".join(
        [embed.title or "", embed.description or ""]
        + [f"{f.name}\n{f.value}" for f in embed.fields]
    )


def urls(view: discord.ui.View) -> list[str]:
    return [item.url for item in view.children if isinstance(item, discord.ui.Button)]


class _SiteCase(IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.enterContext(override_settings(SITE_URL=SITE))


class RefusalEmbedTests(_SiteCase):
    def test_titles(self) -> None:
        self.assertEqual(REFUSAL_TITLE, "We couldn't sign you up")
        self.assertEqual(PENDING_TITLE, "Your RSVP is pending staff approval")
        self.assertEqual(build_refusal_embed([reason()], EVENT).title, REFUSAL_TITLE)
        self.assertEqual(build_pending_embed([reason()], EVENT).title, PENDING_TITLE)

    def test_each_action_kind_renders_guidance(self) -> None:
        reasons = [
            reason(fixes=[ticket(), host()]),
            reason(
                "steam_id_missing",
                message="Add your Steam ID.",
                fixes=[{"kind": "link_steam", "url": f"{SITE}/edit-profile"}],
            ),
            reason(
                "profile_incomplete",
                fixes=[{"kind": "update_profile", "url": f"{SITE}/profile"}],
            ),
            reason(
                "already_signed_up",
                fixes=[{"kind": "view_event", "url": f"{SITE}/events/7"}],
            ),
            reason(
                "event_not_accepting_signups",
                fixes=[
                    {
                        "kind": "wait_until",
                        "available_at": datetime(2030, 1, 1, tzinfo=UTC),
                    }
                ],
            ),
        ]
        body = text(build_refusal_embed(reasons, EVENT))
        self.assertIn(f"<#{CHANNEL}>", body)
        self.assertIn(f"<@{HOST_ID}>", body)
        self.assertIn("<t:1893456000:R>", body)
        self.assertIn("Add your Steam ID", body)
        self.assertNotIn("ticket was opened", body.lower())

    def test_proof_reasons_lead_with_submit_proof(self) -> None:
        reasons = [
            reason(
                code,
                rule="proof-required",
                message=message,
                params={"metrics": ["mmr"], "max_age_days": 30},
                fixes=[
                    {"kind": "submit_proof", "url": f"{SITE}/profile"},
                    ticket(),
                    host(),
                ],
            )
            for code, message in (
                ("proof_missing", "Staff have not validated your MMR proof."),
                ("proof_stale", "Your validated MMR proof is older than 30 days."),
            )
        ]
        embed = build_refusal_embed(reasons, EVENT)
        self.assertEqual(
            [f.name for f in embed.fields],
            ["Proof not validated", "Proof out of date"],
        )
        for field in embed.fields:
            self.assertEqual(field.value.splitlines()[1], "Submit proof")
        self.assertIn("older than 30 days", text(embed))
        view = build_fix_view(reasons, EVENT)
        labels = [item.label for item in view.children]
        self.assertEqual(labels[0], "Submit proof")
        self.assertEqual(urls(view)[0], f"{SITE}/profile")

    def test_host_without_discord_identity_and_missing_contact(self) -> None:
        body = text(
            build_refusal_embed(
                [
                    reason(fixes=[host(discord_user_id=None)]),
                    reason(
                        "conduct_below_threshold",
                        fixes=[
                            {
                                "kind": "contact_host",
                                "label": "Contact the event organizers",
                            }
                        ],
                    ),
                ],
                EVENT,
            )
        )
        self.assertNotIn("<@", body)
        self.assertIn("Contact the event organizers", body)

    def test_invalid_discord_ids_never_become_mentions(self) -> None:
        body = text(
            build_refusal_embed(
                [
                    reason(
                        fixes=[
                            {"kind": "open_ticket", "channel_id": "everyone"},
                            host(discord_user_id="12>@everyone"),
                        ]
                    )
                ],
                EVENT,
            )
        )
        self.assertNotIn("<#everyone", body)
        self.assertNotIn("<@12", body)

    def test_unknown_action_and_missing_fix_keep_safe_message(self) -> None:
        body = text(
            build_refusal_embed(
                [reason("brand_new_code", fixes=[{"kind": "teleport", "url": None}])],
                EVENT,
            )
        )
        self.assertIn("This event requires staff-verified MMR.", body)

    def test_mention_shaped_labels_are_escaped(self) -> None:
        embed = build_refusal_embed(
            [
                reason(
                    message="@everyone hi <@&1>", fixes=[ticket() | {"label": "@here"}]
                )
            ],
            EVENT,
        )
        body = text(embed)
        self.assertNotIn("@everyone", body.replace("@​everyone", ""))
        self.assertNotIn("@here", body.replace("@​here", ""))
        self.assertNotIn("<@&1>", body)

    def test_25_reasons_fit_and_26_overflow_with_count(self) -> None:
        many = [reason(f"code_{i}", message=f"Reason {i}") for i in range(26)]
        fit = build_refusal_embed(many[:25], EVENT)
        self.assertEqual(len(fit.fields), 25)
        self.assertTrue(all("more" not in f.name.lower() for f in fit.fields))
        over = build_refusal_embed(many, EVENT)
        self.assertEqual(len(over.fields), 25)
        self.assertIn("2 more", over.fields[-1].name)
        self.assertIn(EVENT.url, over.fields[-1].value)
        self.assertEqual(len(many), 26)

    def test_long_values_and_total_budget(self) -> None:
        long = [reason(f"code_{i}", message="x" * 2000) for i in range(25)]
        embed = build_refusal_embed(long, EVENT)
        self.assertLessEqual(len(embed), 6000)
        for f in embed.fields:
            self.assertLessEqual(len(f.value), 1024)
            self.assertLessEqual(len(f.name), 256)
        self.assertIn("more", embed.fields[-1].name)
        self.assertIn(EVENT.url, embed.fields[-1].value)

    def test_long_title_is_capped(self) -> None:
        event = EventPresentation(event_id=7, title="T" * 500, url=EVENT.url)
        embed = build_refusal_embed([reason()], event)
        self.assertLessEqual(len(embed), 6000)
        self.assertLessEqual(len(embed.title or ""), 256)


class FixViewTests(_SiteCase):
    async def test_allowed_destinations_only_and_dedupe(self) -> None:
        view = build_fix_view(
            [
                reason(
                    fixes=[ticket(f"https://discord.com/channels/{GUILD}/{CHANNEL}")]
                ),
                reason(
                    fixes=[{"kind": "update_profile", "url": "javascript:alert(1)"}]
                ),
                reason(
                    fixes=[{"kind": "update_profile", "url": "http://site.example/p"}]
                ),
                reason(
                    fixes=[{"kind": "update_profile", "url": "https://evil.example/p"}]
                ),
                reason(fixes=[{"kind": "update_profile", "url": f"{SITE}.evil/p"}]),
                reason(fixes=[{"kind": "link_steam", "url": f"{SITE}/edit-profile"}]),
                reason(fixes=[{"kind": "link_steam", "url": f"{SITE}/edit-profile"}]),
            ],
            EVENT,
        )
        self.assertEqual(
            urls(view),
            [
                f"https://discord.com/channels/{GUILD}/{CHANNEL}",
                f"{SITE}/edit-profile",
                EVENT.url,
            ],
        )

    async def test_channel_without_guild_has_no_button(self) -> None:
        view = build_fix_view([reason(fixes=[ticket()])], EVENT)
        self.assertEqual(urls(view), [EVENT.url])

    async def test_view_stays_within_component_limits(self) -> None:
        reasons = [
            reason(
                fixes=[
                    {
                        "kind": "update_profile",
                        "url": f"{SITE}/p/{i}",
                        "label": "L" * 200,
                    }
                ]
            )
            for i in range(40)
        ]
        view = build_fix_view(reasons, EVENT)
        self.assertLessEqual(len(view.children), 25)
        for item in view.children:
            self.assertLessEqual(len(item.label or ""), 80)

    async def test_missing_event_url_is_skipped(self) -> None:
        event = EventPresentation(event_id=7, title="E", url="javascript:x")
        self.assertEqual(urls(build_fix_view([reason()], event)), [])


def restricted(**fix: Any) -> ReasonPayload:
    return reason(
        "rsvp_restricted",
        severity="block",
        rule="rsvp-restricted-maybe-only",
        message="Your RSVPs for this organization are limited to Maybe.",
        fixes=[{"kind": "sign_up_maybe", "label": "Sign up as Maybe", **fix}, host()],
    )


class SignUpMaybeTests(_SiteCase):
    async def test_maybe_button_reuses_the_tentative_custom_id(self) -> None:
        view = build_fix_view([restricted(), restricted()], EVENT)
        buttons = [b for b in view.children if isinstance(b, discord.ui.Button)]
        maybe = [b for b in buttons if b.custom_id]
        self.assertEqual(len(maybe), 1)
        self.assertEqual(maybe[0].custom_id, "event_tentative:7")
        self.assertEqual(maybe[0].label, "Sign up as Maybe")
        self.assertIs(buttons[0], maybe[0])
        self.assertEqual(
            [b.url for b in buttons if b.url], [f"{SITE}/user/3", EVENT.url]
        )

    async def test_maybe_fix_url_never_becomes_a_link(self) -> None:
        view = build_fix_view([restricted(url=f"{SITE}/events/7")], EVENT)
        labels = [b.label for b in view.children if isinstance(b, discord.ui.Button)]
        self.assertEqual(labels.count("Sign up as Maybe"), 1)
        self.assertIn("View event", labels)

    async def test_maybe_button_keeps_room_within_limits(self) -> None:
        reasons = [restricted()] + [
            reason(fixes=[{"kind": "update_profile", "url": f"{SITE}/p/{i}"}])
            for i in range(40)
        ]
        view = build_fix_view(reasons, EVENT)
        self.assertLessEqual(len(view.children), 25)
        self.assertEqual(view.children[0].custom_id, "event_tentative:7")

    def test_embed_guidance_points_at_the_button(self) -> None:
        embed = build_refusal_embed([restricted()], EVENT)
        self.assertIn("Sign up as Maybe", text(embed))
        self.assertIn("RSVP restricted", text(embed))


class MembershipFixTests(_SiteCase):
    async def test_join_and_discord_signup_links(self) -> None:
        invite = "https://discord.gg/abcDEF"
        server = f"https://discord.com/channels/{GUILD}"
        post = f"https://discord.com/channels/{GUILD}/{CHANNEL}/{HOST_ID}"
        view = build_fix_view(
            [
                reason("not_a_member", fixes=[{"kind": "join_org", "url": invite}]),
                reason(
                    "membership_unverified",
                    fixes=[{"kind": "sign_up_in_discord", "url": post}],
                ),
                reason(
                    "membership_unverified",
                    fixes=[{"kind": "sign_up_in_discord", "url": server}],
                ),
                reason(fixes=[{"kind": "join_org", "url": "https://discord.gg/x?y=1"}]),
                reason(fixes=[{"kind": "join_org", "url": "https://evil.gg/abc"}]),
            ],
            EVENT,
        )
        self.assertEqual(urls(view), [invite, post, server, EVENT.url])

    def test_default_labels(self) -> None:
        embed = build_refusal_embed(
            [
                reason("not_a_member", fixes=[{"kind": "join_org"}]),
                reason("membership_unverified", fixes=[{"kind": "sign_up_in_discord"}]),
            ],
            EVENT,
        )
        self.assertIn("Join the organization", text(embed))
        self.assertIn("Sign up from Discord", text(embed))
        self.assertIn("Members only", text(embed))
