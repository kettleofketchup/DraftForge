from typing import Any

from app.models import CustomUser
from common.game import GameType
from events.models import Event, EventSignup
from events.signups.lifecycle import process_rsvp
from events.tests.actors import SYSTEM
from events.tests.base import EventTestCase
from org.models import OrgUser, OrgUserGameMmr
from org.models_profiles import PlayerDotaProfile


def mmr_gate(
    *,
    min: int | None = None,
    max: int | None = None,
    band_size: int = 500,
    band_count: int = 2,
    metric: str = "dota_mmr_verified",
    on_missing: str = "out_of_range",
) -> dict[str, Any]:
    return {
        "metric": metric,
        "min": min,
        "max": max,
        "band_size": band_size,
        "band_count": band_count,
        "on_missing": on_missing,
    }


def roster(
    key: str,
    capacity: int,
    gates: list[dict[str, Any]] | None = None,
    seats: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "name": key.title(),
        "capacity": capacity,
        "gates": gates or [],
        "special_seats": seats or [],
    }


class RosterTestCase(EventTestCase):
    def gated_event(self, *rosters: dict[str, Any], **fields: Any) -> Event:
        return self.make_event(roster_template={"rosters": list(rosters)}, **fields)

    def member(
        self,
        mmr: int | None = None,
        *,
        reported: int | None = None,
        battle_cup: int | None = None,
        medal: str = "",
    ) -> CustomUser:
        user = self.make_user()
        org_user = OrgUser.objects.get(user=user, organization=self.org)
        if mmr is not None:
            org_user.has_active_dota_mmr = True
            org_user.save(update_fields=["has_active_dota_mmr"])
            OrgUserGameMmr.objects.create(
                org_user=org_user, game_type=GameType.DOTA2, mmr=mmr
            )
        if reported is not None or battle_cup is not None or medal:
            PlayerDotaProfile.objects.create(
                org_user=org_user,
                mmr=reported,
                battle_cup_tier=battle_cup,
                rank_medal=medal,
            )
        return user

    def rsvp(self, event: Event, user: CustomUser) -> EventSignup:
        signup = process_rsvp(event, user, actor=SYSTEM)
        signup.refresh_from_db()
        return signup

    def fresh(self, signup: EventSignup) -> EventSignup:
        signup.refresh_from_db()
        return signup
