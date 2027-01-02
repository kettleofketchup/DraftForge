from django.db import models

from seasons import types


def _label(value: str) -> str:
    return value.replace("_", " ").capitalize()


def _text_choices(name: str, values: tuple[str, ...]) -> type[models.TextChoices]:
    return models.TextChoices(
        name, [(value.upper(), (value, _label(value))) for value in values]
    )


SeasonStatus = _text_choices("SeasonStatus", types.SEASON_STATUSES)
SeasonFormat = _text_choices("SeasonFormat", types.SEASON_FORMATS)
PointsModel = _text_choices("PointsModel", types.POINTS_MODELS)
Tiebreaker = _text_choices("Tiebreaker", types.TIEBREAKERS)
TeamStatus = _text_choices("TeamStatus", types.TEAM_STATUSES)
MemberRole = _text_choices("MemberRole", types.MEMBER_ROLES)
LeftReason = _text_choices("LeftReason", types.LEFT_REASONS)
MatchStage = _text_choices("MatchStage", types.MATCH_STAGES)
MatchStatus = _text_choices("MatchStatus", types.MATCH_STATUSES)
ReportResponse = _text_choices("ReportResponse", types.REPORT_RESPONSES)
ProposalStatus = _text_choices("ProposalStatus", types.PROPOSAL_STATUSES)
NextSlot = _text_choices("NextSlot", types.NEXT_SLOTS)
NoticeStatus = _text_choices("NoticeStatus", types.NOTICE_STATUSES)
ChannelState = _text_choices("ChannelState", types.CHANNEL_STATES)

MATCH_BEST_OF_CHOICES: list[tuple[int, str]] = [
    (value, f"Best of {value}") for value in types.MATCH_BEST_OF
]
PLAYOFF_SIZE_CHOICES: list[tuple[int, str]] = [
    (value, str(value)) for value in types.PLAYOFF_SIZES
]
PLAYOFF_BEST_OF_CHOICES: list[tuple[int, str]] = [
    (value, f"Best of {value}") for value in types.PLAYOFF_BEST_OF
]
