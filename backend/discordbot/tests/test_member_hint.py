from unittest import TestCase
from unittest.mock import MagicMock

import discord

from discordbot.membership.hint import member_hint
from discordbot.schemas import (
    ReactionSignupRequest,
    SignupButtonRequest,
    SignupModalSubmitRequest,
    TentativeButtonRequest,
)

GUILD = 876543210987654321
ROLE = 111111111111111111


def _role(role_id: int, *, default: bool = False) -> MagicMock:
    role = MagicMock()
    role.id = role_id
    role.is_default.return_value = default
    return role


class MemberHintTests(TestCase):
    def test_guild_member_roles_without_everyone(self) -> None:
        member = MagicMock(spec=discord.Member)
        member.roles = [_role(GUILD, default=True), _role(ROLE)]
        self.assertEqual(
            member_hint(member, GUILD),
            {"member_role_ids": [str(ROLE)], "guild_id": str(GUILD)},
        )

    def test_no_hint_outside_a_guild(self) -> None:
        self.assertEqual(member_hint(MagicMock(spec=discord.User), None), {})
        self.assertEqual(member_hint(None, GUILD), {})


class RequestSchemaTests(TestCase):
    def test_signup_requests_carry_member_roles(self) -> None:
        hint = {"member_role_ids": [str(ROLE)], "guild_id": str(GUILD)}
        for schema, body in (
            (SignupButtonRequest, {"event_id": 1, "discord_user_id": "2"}),
            (TentativeButtonRequest, {"event_id": 1, "discord_user_id": "2"}),
            (
                SignupModalSubmitRequest,
                {"event_id": 1, "discord_user_id": "2", "values": {}},
            ),
            (
                ReactionSignupRequest,
                {
                    "discord_message_id": "3",
                    "discord_user_id": "2",
                    "attempt_id": "6f1c2a6e-8a4b-4b0e-9d7b-0c1f2e3d4a5b",
                },
            ),
        ):
            with self.subTest(schema=schema.__name__):
                parsed = schema.model_validate({**body, **hint})
                self.assertEqual(parsed.member_role_ids, [str(ROLE)])
                self.assertEqual(parsed.guild_id, str(GUILD))
                older = schema.model_validate(body)
                self.assertIsNone(older.member_role_ids)
