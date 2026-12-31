from dataclasses import dataclass, field


@dataclass(frozen=True)
class Pair:
    a: int
    b: int | None


@dataclass(frozen=True)
class TeamIn:
    id: int
    withdrawn: bool
    seed: int | None


@dataclass(frozen=True)
class MatchIn:
    round: int
    stage: str
    status: str
    team_a: int
    team_b: int | None
    a_wins: int
    b_wins: int
    winner: int | None
    forfeit_by: int | None
    double_forfeit: bool
    best_of: int


@dataclass(frozen=True)
class Row:
    rank: int
    team_id: int
    withdrawn: bool
    played: int
    wins: int
    draws: int
    losses: int
    game_wins: int
    game_losses: int
    game_diff: int
    points: int
    byes: int
    tiebreak: dict[str, float] = field(default_factory=dict)
