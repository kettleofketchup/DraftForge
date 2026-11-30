from typing import Any

from tournament.models import Team


def save_team_fields(team: Team, **fields: Any) -> Team:
    fresh = Team.objects.nocache().get(pk=team.pk)
    for name, value in fields.items():
        setattr(fresh, name, value)
    fresh.save(update_fields=list(fields))
    return fresh
