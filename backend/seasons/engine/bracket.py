def _check_size(size: int) -> None:
    if size < 2 or size & (size - 1):
        raise ValueError("bracket size must be a power of two >= 2")


def _seed_order(size: int) -> list[int]:
    if size == 2:
        return [1, 2]
    order: list[int] = []
    for seed in _seed_order(size // 2):
        order += [seed, size + 1 - seed]
    return order


def bracket_positions(size: int) -> list[tuple[int, int]]:
    _check_size(size)
    order = _seed_order(size)
    return [(order[i], order[i + 1]) for i in range(0, size, 2)]


def bracket_rounds(size: int) -> int:
    _check_size(size)
    return size.bit_length() - 1
