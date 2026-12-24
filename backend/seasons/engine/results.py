from seasons.engine.standings import sweep_wins

PLAYOFF = "playoff"


class InvalidResult(ValueError):
    pass


def validate_games(
    games: list[int], team_a: int, team_b: int, best_of: int, *, stage: str
) -> tuple[int, int, int | None]:
    if not games:
        raise InvalidResult("Enter at least one game.")
    if any(winner not in (team_a, team_b) for winner in games):
        raise InvalidResult("Every game winner must be one of the two teams.")
    a_wins = sum(winner == team_a for winner in games)
    b_wins = len(games) - a_wins
    if best_of % 2 == 0:
        if stage == PLAYOFF:
            raise InvalidResult("Playoff matches cannot be an even best-of.")
        if len(games) != best_of:
            raise InvalidResult(f"A best of {best_of} has exactly {best_of} games.")
        if a_wins == b_wins:
            return a_wins, b_wins, None
        return a_wins, b_wins, team_a if a_wins > b_wins else team_b
    clinch = sweep_wins(best_of)
    a_seen = b_seen = 0
    for number, winner in enumerate(games, start=1):
        if winner == team_a:
            a_seen += 1
        else:
            b_seen += 1
        if max(a_seen, b_seen) == clinch and number != len(games):
            raise InvalidResult("No game can follow the clinching game.")
    if max(a_wins, b_wins) != clinch:
        raise InvalidResult(f"The winner needs exactly {clinch} game wins.")
    return a_wins, b_wins, team_a if a_wins == clinch else team_b
