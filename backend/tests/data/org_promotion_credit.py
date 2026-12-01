"""Synthetic scope owned by the organization promotion credit browser tests."""

from typing import Final

from tests.data.models import TestOrganization, TestUser

CREDIT_ORG: Final = TestOrganization(
    pk=63, name="Org Promotion Credit", timezone="America/New_York"
)
CREDIT_CONTROL_ORG: Final = TestOrganization(
    pk=64, name="Promotion Credit Control", timezone="America/New_York"
)
CREDIT_GUILD_ID: Final = "950000000000000001"
CREDIT_EVENT_NAME: Final = "Org Promotion Credit Event"
CREDIT_ROLE_USERS: Final[dict[str, TestUser]] = {
    role: TestUser(
        pk=9500 + index,
        username=f"credit_{role}",
        nickname=f"Credit {role.title()}",
        discord_id=str(950_000_000_000_001_000 + index),
    )
    for index, role in enumerate(("admin", "promoter", "target", "outsider"))
}
