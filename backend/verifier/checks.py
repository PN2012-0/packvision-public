"""Re-check a packing plan from the raw order, using whole-number arithmetic only.

Every check runs even when an earlier one fails, so one report lists every problem.
Items are treated as rigid blocks with their weight at the centre.
"""
from collections import Counter
from collections.abc import Iterable, Mapping
from itertools import combinations

from backend.models import BoxType, Check, Order, PackingPlan, Placement, Product, Verification
from backend.models.strength import product_carries_g

AXES = "xyz"
Problem = tuple[list[str], str]  # item ids, explanation


def verify(plan: PackingPlan, order: Order, products: Mapping[str, Product],
           boxes: Mapping[str, BoxType]) -> Verification:
    needed = _needed(order)
    packed = [(n, boxes.get(b.box_type_id), b) for n, b in enumerate(plan.boxes, 1)]
    known = [(n, box, b.placements) for n, box, b in packed if box]
    groups = [(n, b.placements) for n, _, b in packed]
    product_of = {item: products.get(product_id) for item, product_id in needed.items()}

    checks = [
        _check("known_boxes", _known_boxes(packed)),
        _check("all_items_once", _all_items_once(groups, needed)),
        _check("dimensions", _dimensions(groups, product_of)),
        _check("allowed_rotation", _allowed_rotation(groups, product_of)),
        _check("inside_box", _inside_box(known)),
        _check("no_overlap", _no_overlap(groups)),
        _check("supported", _supported(groups)),
        _check("stacking_limit", _stacking(groups, _carries(groups, product_of))),
        _check("weight_limit", _weight_limit(known, product_of)),
        _check("loading_order", _loading_order(groups)),
    ]
    return Verification(valid=all(c.passed for c in checks), checks=checks)


def _check(name: str, problems: Iterable[Problem]) -> Check:
    found = list(problems)
    ids = sorted({i for items, _ in found for i in items})
    return Check(name=name, passed=not found, item_ids=ids, detail=" ".join(t for _, t in found))


def _needed(order: Order) -> dict[str, str]:
    """Item id -> product id. Units are numbered across repeated lines of one product."""
    totals = Counter()
    for line in order.lines:
        totals[line.product_id] += line.quantity
    return {f"{product}#{unit}": product
            for product, count in totals.items() for unit in range(1, count + 1)}


def _known_boxes(packed):
    for n, box, b in packed:
        if box is None:
            yield [], f"Box {n} has the unknown type '{b.box_type_id}'."
    used = Counter(box.id for _, box, _ in packed if box)
    stock = {box.id: box.stock for _, box, _ in packed if box}
    for box_id, count in used.items():
        if count > stock[box_id]:
            yield [], f"The plan uses {count} of '{box_id}' but only {stock[box_id]} are in stock."


def _all_items_once(groups, needed):
    seen = Counter(p.item_id for _, placements in groups for p in placements)
    for item in needed:
        if item not in seen:
            yield [item], f"{item} is missing."
    for item, count in seen.items():
        if item not in needed:
            yield [item], f"{item} is not in the order."
        elif count > 1:
            yield [item], f"{item} is placed {count} times."


def _dimensions(groups, product_of):
    for _, placements in groups:
        for p in placements:
            product = product_of.get(p.item_id)
            if product is None:
                yield [p.item_id], f"{p.item_id} has no product to compare with."
                continue
            true_size = dict(zip("lwh", product.size_mm))
            expected = tuple(true_size[letter] for letter in p.orientation)
            if p.size_mm != expected:
                yield [p.item_id], (f"{p.item_id} is {_mm(p.size_mm)}, but orientation "
                                    f"{p.orientation} of the real product is {_mm(expected)}.")


def _allowed_rotation(groups, product_of):
    for _, placements in groups:
        for p in placements:
            product = product_of.get(p.item_id)
            if product and product.keep_upright and p.orientation[2] != "h":
                yield [p.item_id], f"{p.item_id} must stay upright but is laid on its side."
            elif product and not product.allow_rotation and tuple(p.size_mm) != tuple(product.size_mm):
                yield [p.item_id], f"{p.item_id} must not be turned."


def _inside_box(known):
    for n, box, placements in known:
        for p in placements:
            for axis, start, size, limit in zip(AXES, p.position_mm, p.size_mm, box.inner_mm):
                if start < 0 or start + size > limit:
                    yield [p.item_id], (f"{p.item_id} spans {start} to {start + size} mm along {axis}, "
                                        f"outside box {n} (0 to {limit} mm).")


def _no_overlap(groups):
    for n, placements in groups:
        for a, b in combinations(placements, 2):
            depth = [_shared(a, b, axis) for axis in range(3)]
            if min(depth) > 0:
                yield [a.item_id, b.item_id], (f"{a.item_id} and {b.item_id} overlap by "
                                               f"{_mm(depth)} in box {n}.")


def _supported(groups):
    for _, placements in groups:
        for p in placements:
            if p.position_mm[2] == 0:
                continue
            under = [q for q in placements if q is not p and _rests_on(p, q)]
            if not under:
                yield [p.item_id], f"{p.item_id} floats {p.position_mm[2]} mm above the floor."
            elif not _balanced(p, under):
                yield [p.item_id], f"{p.item_id} would tip: its centre is not over its supports."


def _carries(groups, product_of):
    """Weight of each item, and the most it can carry with the side that is on top."""
    return {p.item_id: (product.weight_g, product_carries_g(product, p.size_mm[0], p.size_mm[1]))
            for _, placements in groups for p in placements if (product := product_of.get(p.item_id))}


def _stacking(groups, rules):
    """rules: id -> (own weight, most weight on top or None). Everything resting on an item, directly or
    through others, counts with its full weight, which is more cautious than sharing it between supports."""
    for _, placements in groups:
        if not any(rules.get(p.item_id, (0, None))[1] is not None for p in placements):
            continue
        on = {p.item_id: {q.item_id for q in placements if q is not p and _rests_on(q, p)} for p in placements}
        for p in placements:
            limit = rules.get(p.item_id, (0, None))[1]
            if limit is None:
                continue
            above, new = set(), on[p.item_id]
            while new:
                above |= new
                new = {i for j in new for i in on[j]} - above
            total = sum(rules.get(i, (0, None))[0] for i in above)
            if total > limit:
                yield [p.item_id, *sorted(above)], f"{p.item_id} carries {total} g, more than the {limit} g it can take."


def _weight_limit(known, product_of):
    for n, box, placements in known:
        total = sum(product_of[p.item_id].weight_g for p in placements if product_of.get(p.item_id))
        if total > box.max_load_g:
            yield [], f"Box {n} holds {total} g, over its limit of {box.max_load_g} g."


def _loading_order(groups):
    for n, placements in groups:
        for step, count in Counter(p.step for p in placements).items():
            if count > 1:
                yield [p.item_id for p in placements if p.step == step], f"Box {n} repeats step {step}."
        for a, b in combinations(placements, 2):
            # Pairs that overlap in height too are reported by the overlap check instead.
            if _shared(a, b, 0) > 0 and _shared(a, b, 1) > 0 and _shared(a, b, 2) <= 0:
                low, high = (a, b) if a.position_mm[2] < b.position_mm[2] else (b, a)
                if low.step > high.step:
                    yield [low.item_id, high.item_id], (f"{low.item_id} goes in after {high.item_id}, "
                                                        "which covers it.")


def _shared(a: Placement, b: Placement, axis: int) -> int:
    """Length two items share along one axis. Zero or less means they only touch or are apart."""
    return (min(a.position_mm[axis] + a.size_mm[axis], b.position_mm[axis] + b.size_mm[axis])
            - max(a.position_mm[axis], b.position_mm[axis]))


def _rests_on(top: Placement, base: Placement) -> bool:
    return (top.position_mm[2] == base.position_mm[2] + base.size_mm[2]
            and _shared(top, base, 0) > 0 and _shared(top, base, 1) > 0)


def _balanced(p: Placement, under: list[Placement]) -> bool:
    """True if the centre is strictly inside the convex outline of all contact areas.

    Uses doubled coordinates so the centre is a whole number. The centre is inside
    exactly when no line through it leaves every contact corner on one side.
    """
    cx, cy = (2 * p.position_mm[i] + p.size_mm[i] for i in (0, 1))
    corners = []
    for q in under:
        xs, ys = ((2 * max(p.position_mm[i], q.position_mm[i]),
                   2 * min(p.position_mm[i] + p.size_mm[i], q.position_mm[i] + q.size_mm[i]))
                  for i in (0, 1))
        corners += [(x - cx, y - cy) for x in xs for y in ys]
    # If the centre is outside or on the edge, some corner direction is an extreme one:
    # every other corner then lies on one side of the line through it and the centre.
    corners = [c for c in corners if c != (0, 0)]  # a corner at the centre has no direction
    for ax, ay in corners:
        sides = [ax * by - ay * bx for bx, by in corners]
        if min(sides) >= 0 or max(sides) <= 0:
            return False
    return bool(corners)


def _mm(size) -> str:
    return " × ".join(map(str, size)) + " mm"
