import networkx as nx

from seasons.engine.standings import coin_flip_key
from seasons.engine.types import Pair, Row

MAX_NODES = 33
MAX_EDGES = 17
MAX_RANK_DISTANCE = 32
MAX_POINTS_DIFF = 127

W_RANK = 2**16
W_BYE_RANK = 2**26
W_SCORE = 2**32
W_REMATCH = 2**44
C_MAX = 2**50

_BYE = -1


def swiss_round_limit(n: int) -> int:
    if n <= 0:
        return 0
    return n - 1 if n % 2 == 0 else n


def pair_round_one(
    team_ids_with_seed: list[tuple[int, int | None]], season_pk: int
) -> list[Pair]:
    seeded = sorted(
        (t for t in team_ids_with_seed if t[1] is not None),
        key=lambda t: (t[1], coin_flip_key(season_pk, t[0])),
    )
    unseeded = sorted(
        (t for t in team_ids_with_seed if t[1] is None),
        key=lambda t: coin_flip_key(season_pk, t[0]),
    )
    order = [tid for tid, _ in seeded + unseeded]
    bye: list[Pair] = []
    if len(order) % 2 == 1:
        bye = [Pair(order[-1], None)]
        order = order[:-1]
    half = len(order) // 2
    return [Pair(order[i], order[half + i]) for i in range(half)] + bye


def tie_term(i: int, j: int) -> int:
    return i * MAX_NODES + j


def pair_cost(i: int, j: int, points_i: int, points_j: int, rematch: bool) -> int:
    return (
        (W_REMATCH if rematch else 0)
        + W_SCORE * abs(points_i - points_j)
        + W_RANK * abs(i - j)
        + tie_term(i, j)
    )


def bye_cost(i: int, bottom: int, bye_index: int) -> int:
    return W_BYE_RANK * (bottom - i) + tie_term(i, bye_index)


def pair_next_round(
    rows: list[Row],
    played_pairs: set[frozenset[int]],
    byes_received: dict[int, int],
) -> list[Pair]:
    active = sorted(
        (r for r in rows if not r.withdrawn), key=lambda r: (r.rank, r.team_id)
    )
    n = len(active)
    if n == 0:
        return []
    if n == 1:
        return [Pair(active[0].team_id, None)]

    graph = nx.Graph()
    graph.add_nodes_from(range(n))
    for i in range(n):
        for j in range(i + 1, n):
            a, b = active[i], active[j]
            rematch = frozenset((a.team_id, b.team_id)) in played_pairs
            cost = pair_cost(i, j, a.points, b.points, rematch)
            graph.add_edge(i, j, weight=C_MAX - cost)

    if n % 2 == 1:
        fewest = min(byes_received.get(r.team_id, 0) for r in active)
        eligible = [
            i for i, r in enumerate(active) if byes_received.get(r.team_id, 0) == fewest
        ]
        bottom = eligible[-1]
        graph.add_node(_BYE)
        for i in eligible:
            graph.add_edge(i, _BYE, weight=C_MAX - bye_cost(i, bottom, n))

    matching = nx.max_weight_matching(graph, maxcardinality=True, weight="weight")
    pairs: list[tuple[int, int | None]] = []
    bye_pair: list[Pair] = []
    for u, v in matching:
        if _BYE in (u, v):
            team = v if u == _BYE else u
            bye_pair.append(Pair(active[team].team_id, None))
            continue
        pairs.append((min(u, v), max(u, v)))
    pairs.sort()
    return [Pair(active[i].team_id, active[j].team_id) for i, j in pairs] + bye_pair


def rematches(pairs: list[Pair], played_pairs: set[frozenset[int]]) -> int:
    return sum(
        1 for p in pairs if p.b is not None and frozenset((p.a, p.b)) in played_pairs
    )
