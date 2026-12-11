from django.test import TestCase
from django.utils import timezone

from app.models import CustomUser
from user.models import PositionsModel
from user.serializers import TournamentUserSerializer, UserSerializer


class UserSerializerSteamNotFoundTests(TestCase):
    def make(self, username: str, **fields: object) -> CustomUser:
        return CustomUser.objects.create(
            username=username,
            positions=PositionsModel.objects.create(),
            steam_account_id=870000 + len(username),
            **fields,
        )

    def test_flag_values(self) -> None:
        now = timezone.now()
        cases: list[tuple[str, dict[str, object], bool]] = [
            ("usn_legacy", {}, False),
            ("usn_flagged", {"steam_account_not_found_at": now}, True),
            (
                "usn_verified_flagged",
                {"steam_account_not_found_at": now, "steam_account_verified_at": now},
                False,
            ),
            ("usn_unreachable", {"steam_account_lookup_failed_at": now}, False),
        ]
        for username, fields, expected in cases:
            with self.subTest(username):
                data = UserSerializer(self.make(username, **fields)).data
                self.assertIs(data["steam_account_not_found"], expected)

    def test_field_is_read_only(self) -> None:
        self.assertTrue(UserSerializer().fields["steam_account_not_found"].read_only)

    def test_tournament_user_payload_omits_flag(self) -> None:
        user = self.make("usn_tournament", steam_account_not_found_at=timezone.now())
        self.assertNotIn("steam_account_not_found", TournamentUserSerializer(user).data)
