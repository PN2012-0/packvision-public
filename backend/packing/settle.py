"""Pack chosen boxes again in a steadier way: heavy items low, nothing hanging over, as few layers as possible.

The boxes, their contents and the price stay the same. Only the places inside a box change.
"""
from collections.abc import Sequence
from time import perf_counter

from backend.models import BoxType
from backend.packing import heuristic
from backend.packing.geometry import Item, Placed
from backend.packing.steady import Steady

SECONDS = 2  # for all boxes of one order
MOST_ITEMS = 150
RULES = ((2, 5, 0, 1), (2, 0, 1, 5), (5, 2, 1, 0))
ORDERS = (
    lambda i: (i.top_layer, -i.weight, -i.volume),
    lambda i: (i.top_layer, -max(s[0] * s[1] for _, s in i.options), -i.weight),
    lambda i: (i.top_layer, -i.volume),
)


def settle(packed: Sequence[tuple[BoxType, list[Placed]]]) -> list[tuple[BoxType, list[Placed]]]:
    start = perf_counter()
    return [(box, _steadiest(box, placed, start + SECONDS * n / len(packed))) for n, (box, placed) in enumerate(packed, 1)]


def penalty(placed: Sequence[Placed], box: BoxType) -> float:
    return Steady.of([(p.at, p.size, p.item.weight) for p in placed], box.inner_mm[1]).penalty(driving=False)


def _steadiest(box: BoxType, placed: list[Placed], deadline: float) -> list[Placed]:
    best, score = placed, penalty(placed, box)
    items = [p.item for p in placed]
    if not score or len(items) > MOST_ITEMS:
        return best
    for careful in ("always", "when possible"):
        found = 0
        for top in _heights(items, box):
            lower = box.model_copy(update={"inner_mm": (*box.inner_mm[:2], top)})
            for rule in RULES:
                for key in ORDERS:
                    now = heuristic.pack_once(sorted(items, key=key), lower, rule, careful)
                    if now:
                        found += 1
                        points = penalty(now, box)
                        if points < score:
                            best, score = now, points
                    if not score or perf_counter() > deadline:
                        return best
        if found:
            break
    return best


def _heights(items: list[Item], box: BoxType) -> list[int]:
    x, y, z = box.inner_mm
    least = max(sum(i.volume for i in items) / (x * y), max(min(s[2] for _, s in i.options) for i in items))
    return sorted({round(least * k) for k in (1, 1.2, 1.5, 2) if least * k < z} | {z})
