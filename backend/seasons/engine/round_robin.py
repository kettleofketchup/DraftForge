from seasons.engine.types import Pair


def _normalize(a: int | None, b: int | None) -> Pair:
    if a is None:
        assert b is not None
        return Pair(b, None)
    return Pair(a, b)


def round_robin(team_ids: list[int], *, double: bool) -> list[list[Pair]]:
    if not team_ids:
        return []
    if len(team_ids) == 1:
        return [[Pair(team_ids[0], None)] for _ in range(2 if double else 1)]
    t: list[int | None] = list(team_ids)
    if len(t) % 2 == 1:
        t.append(None)
    m = len(t)
    rounds: list[list[Pair]] = []
    for r in range(m - 1):
        pairs: list[Pair] = []
        for i in range(m // 2):
            a, b = t[i], t[m - 1 - i]
            if i == 0 and r % 2 == 1:
                a, b = b, a
            pairs.append(_normalize(a, b))
        rounds.append(pairs)
        t = [t[0], t[-1], *t[1:-1]]
    if double:
        rounds += [
            [Pair(p.b, p.a) if p.b is not None else p for p in rnd] for rnd in rounds
        ]
    return rounds
