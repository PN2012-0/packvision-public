"""Two simple packing methods to compare PackVision with.

They use the same items, boxes, stock and physical rules, and their plans are verified in the
same way. They are deliberately plain, but not made worse than they need to be.
"""
from collections import Counter
from collections.abc import Mapping
from time import perf_counter

from backend.models import BoxType, Order, PackedBox, PackingPlan, Product
from backend.packing import heuristic
from backend.packing.geometry import Item, Placed, fits_alone, to_placements, volume
from backend.packing.selector import expand

Packed = list[tuple[BoxType, list[Placed]]]


def one_per_box(plan_id: str, order: Order, products: Mapping[str, Product], boxes: list[BoxType]) -> PackingPlan:
    """Every item gets its own box: the smallest in stock that it fits."""
    started = perf_counter()
    used: Counter = Counter()
    packed: Packed = []
    for item in expand(order, products):
        for box in sorted(boxes, key=lambda b: (volume(b), b.price_cents, b.id)):
            if used[box.id] < box.stock and fits_alone(item, box):
                used[box.id] += 1
                packed.append((box, heuristic.pack_all([item], box)))
                break
        else:
            return _plan(plan_id, order, [], started, f"{item.id} fits in no box that is left.")
    return _plan(plan_id, order, packed, started)


def first_fit(plan_id: str, order: Order, products: Mapping[str, Product], boxes: list[BoxType]) -> PackingPlan:
    """Take items in the order given and put each in the first open box where it fits.

    A new box is always the largest in stock. At the end the contents of each box are tried once
    in the cheaper boxes, because a person would not ship a half-empty large box.
    """
    started = perf_counter()
    used: Counter = Counter()
    open_boxes: list[tuple[BoxType, list[Item], list[Placed]]] = []
    for item in expand(order, products):
        for n, (box, items, _) in enumerate(open_boxes):
            placed = heuristic.fill([*items, item], box, heuristic.RULES[0], clear_path=False)
            if len(placed) == len(items) + 1:
                open_boxes[n] = box, [*items, item], placed
                break
        else:
            usable = [b for b in boxes if used[b.id] < b.stock and fits_alone(item, b)]
            if not usable:
                return _plan(plan_id, order, [], started, f"{item.id} fits in no box that is left.")
            box = max(usable, key=lambda b: (volume(b), b.id))
            used[box.id] += 1
            open_boxes.append((box, [item], heuristic.fill([item], box, heuristic.RULES[0], clear_path=False)))
    packed: Packed = []
    for box, items, placed in open_boxes:
        used[box.id] -= 1
        for smaller in sorted(boxes, key=lambda b: (b.price_cents, volume(b), b.id)):
            if smaller.price_cents >= box.price_cents:
                break
            if used[smaller.id] < smaller.stock:
                again = heuristic.fill(items, smaller, heuristic.RULES[0], clear_path=False)
                if len(again) == len(items):
                    box, placed = smaller, again
                    break
        used[box.id] += 1
        packed.append((box, placed))
    return _plan(plan_id, order, packed, started)


def _plan(plan_id: str, order: Order, packed: Packed, started: float, problem: str = "") -> PackingPlan:
    return PackingPlan(
        id=plan_id, order_id=order.id, method="heuristic", notes=[problem] if problem else [],
        boxes=[PackedBox(box_type_id=b.id, placements=to_placements(p)) for b, p in packed],
        cost_cents=sum(b.price_cents for b, _ in packed) if packed else None,
        solve_ms=round((perf_counter() - started) * 1000))
