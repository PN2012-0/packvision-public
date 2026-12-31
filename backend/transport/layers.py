"""Divide one vehicle trip into walls of boxes, from the front wall to the door.

Each wall can be built completely before the next one starts, and no box in it hides another
box of the same wall from the door. Workers follow it, and one photo from the door can show it.
"""
from collections.abc import Sequence

from backend.models import Placement


def shared(a: Placement, b: Placement, axis: int) -> int:
    return (min(a.position_mm[axis] + a.size_mm[axis], b.position_mm[axis] + b.size_mm[axis])
            - max(a.position_mm[axis], b.position_mm[axis]))


def hides(near: Placement, deep: Placement) -> bool:
    """True if `near` stands between `deep` and the door."""
    return near.position_mm[0] >= deep.position_mm[0] + deep.size_mm[0] \
        and shared(near, deep, 1) > 0 and shared(near, deep, 2) > 0


def above(top: Placement, low: Placement) -> bool:
    return top.position_mm[2] >= low.position_mm[2] + low.size_mm[2] \
        and shared(top, low, 0) > 0 and shared(top, low, 1) > 0


def walls(placements: Sequence[Placement]) -> list[list[Placement]]:
    """`placements` must be in an order in which they can be loaded. Numbers the steps again, wall by wall."""
    wall_of: dict[str, int] = {}
    ordered = sorted(placements, key=lambda p: p.step)
    for n, p in enumerate(ordered):
        wall_of[p.item_id] = max([0] + [wall_of[q.item_id] + 1 for q in ordered[:n] if hides(p, q)]
                                 + [wall_of[q.item_id] for q in ordered[:n] if above(p, q)])
    found: list[list[Placement]] = [[] for _ in range(max(wall_of.values(), default=-1) + 1)]
    for p in ordered:
        found[wall_of[p.item_id]].append(p)
    step = 0
    for n, wall in enumerate(found):
        wall.sort(key=lambda p: (p.position_mm[2], p.position_mm[1], p.position_mm[0]))
        found[n] = [p.model_copy(update={"step": step + k}) for k, p in enumerate(wall, 1)]
        step += len(wall)
    return found
