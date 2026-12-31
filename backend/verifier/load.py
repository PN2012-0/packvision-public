"""Re-check a vehicle load from the packing plans, without using the loading code.

This is a mathematical check of rigid boxes. It is not a vehicle safety certificate:
straps, braking and axle loads are not modelled.
"""
from collections import Counter
from collections.abc import Mapping
from itertools import combinations

from backend.models import BoxType, LoadPlan, PackingPlan, Placement, Product, Verification
from backend.models.strength import box_carries_g
from backend.verifier.checks import _balanced, _check, _mm, _rests_on, _shared, _stacking


def verify_load(load: LoadPlan, plans: Mapping[str, PackingPlan], boxes: Mapping[str, BoxType],
                products: Mapping[str, Product]) -> Verification:
    units = {u.id: u for u in load.units}
    trips = [(n, t.placements) for n, t in enumerate(load.trips, 1)]
    checks = [
        _check("all_boxes_once", _all_once(load, trips, units, plans)),
        _check("box_sizes", _sizes(load, trips, units, plans, boxes, products)),
        _check("boxes_upright", ((([p.item_id], f"{p.item_id} is not upright.") for _, ps in trips for p in ps
                                  if p.orientation[2] != "h"))),
        _check("inside_vehicle", _inside(trips, load.vehicle.inner_mm)),
        _check("no_box_overlap", (([a.item_id, b.item_id], f"{a.item_id} and {b.item_id} overlap.")
                                  for _, ps in trips for a, b in combinations(ps, 2)
                                  if min(_shared(a, b, axis) for axis in range(3)) > 0)),
        _check("boxes_supported", _supported(trips)),
        _check("stacking_rules", _rules(load, trips, units, plans, boxes, products)),
        _check("vehicle_weight", _weight(load, trips, units)),
        _check("door_access", _access(trips)),
        _check("stop_order", _stops(trips, units)),
        _check("orders_together", _together(load, trips, units)),
    ]
    return Verification(valid=all(c.passed for c in checks), checks=checks)


def _all_once(load, trips, units, plans):
    packed = Counter(b.box_type_id for u in {u.plan_id for u in load.units} if u in plans for b in plans[u].boxes)
    for t in load.typed:
        packed[t.box_type_id] += t.count
    listed = Counter(u.box_type_id for u in load.units)
    listed += Counter(u.box_type_id for u in load.sent_before)
    if packed != listed or len(units) != len(load.units):
        yield [], "The list of boxes differs from the packing plans."
    seen = Counter(p.item_id for _, ps in trips for p in ps)
    for i in units:
        if i not in seen and not (load.partial and i in load.not_loaded):
            yield [i], f"{i} is not loaded."
    for i, count in seen.items():
        if i not in units:
            yield [i], f"{i} is not in the delivery."
        elif i in load.not_loaded:
            yield [i], f"{i} is loaded and also listed as left behind."
        elif count > 1:
            yield [i], f"{i} is loaded {count} times."


def _sizes(load, trips, units, plans, boxes, products):
    """Outside sizes and weights must follow from the packing plans."""
    for plan_id in {u.plan_id for u in load.units if u.plan_id}:
        plan = plans.get(plan_id)
        if plan is None or not plan.verification or not plan.verification.valid:
            yield [], f"Packing plan {plan_id} is missing or was not verified."
            continue
        real = sorted((b.box_type_id, boxes[b.box_type_id].outer_mm, boxes[b.box_type_id].tare_g + sum(
            products[p.item_id.rsplit("#", 1)[0]].weight_g for p in b.placements)) for b in plan.boxes)
        if real != sorted((u.box_type_id, u.size_mm, u.weight_g) for u in [*load.units, *load.sent_before]
                          if u.plan_id == plan_id):
            yield [], f"Sizes or weights differ from packing plan {plan_id}."
    entered = sorted((t.box_type_id, boxes[t.box_type_id].outer_mm, t.stop, t.order_name, t.fragile,
                      t.weight_g or boxes[t.box_type_id].tare_g + boxes[t.box_type_id].max_load_g)
                     for t in load.typed for _ in range(t.count))
    if entered != sorted((u.box_type_id, u.size_mm, u.stop, u.order_name, u.fragile, u.weight_g)
                         for u in load.units if u.plan_id is None):
        yield [], "The boxes differ from what was typed in."
    for _, ps in trips:
        for p in ps:
            if p.item_id in units:
                sides = dict(zip("lwh", units[p.item_id].size_mm))
                expected = tuple(sides[c] for c in p.orientation)
                if p.size_mm != expected:
                    yield [p.item_id], f"{p.item_id} is {_mm(p.size_mm)} instead of {_mm(expected)}."


def _inside(trips, inner):
    for n, ps in trips:
        for p in ps:
            if any(a < 0 or a + s > limit for a, s, limit in zip(p.position_mm, p.size_mm, inner)):
                yield [p.item_id], f"{p.item_id} is outside the vehicle on trip {n}."


def _supported(trips):
    for _, ps in trips:
        for p in ps:
            if p.position_mm[2]:
                under = [q for q in ps if q is not p and _rests_on(p, q)]
                if not under or not _balanced(p, under):
                    yield [p.item_id], f"{p.item_id} would fall or tip."


def _rules(load, trips, units, plans, boxes, products):
    """Weight on top of each box, the loading height, and vehicles where nothing may be stacked."""
    rules = {}
    for u in units.values():
        limit = 0
        if load.vehicle.stacking and u.box_type_id in boxes:
            limit = box_carries_g(boxes[u.box_type_id], _fragile_inside(u, plans, products))
        rules[u.id] = (u.weight_g, limit)
    yield from _stacking(trips, rules)
    top = load.vehicle.max_height_mm
    for _, ps in trips:
        for p in ps:
            if top and p.position_mm[2] + p.size_mm[2] > top:
                yield [p.item_id], f"{p.item_id} is higher than the loading limit of {top} mm."


def _fragile_inside(u, plans, products) -> bool:
    if u.plan_id not in plans or u.box_index is None or u.box_index >= len(plans[u.plan_id].boxes):
        return u.fragile
    return any(products[p.item_id.rsplit("#", 1)[0]].fragile for p in plans[u.plan_id].boxes[u.box_index].placements)


def _together(load, trips, units):
    """All boxes of one order are in one trip, or all of them stay behind."""
    trip_of = {p.item_id: n for n, ps in trips for p in ps}
    orders = {}
    for u in load.units:
        orders.setdefault(u.group, []).append(u.id)
    for of in orders.values():
        if len({trip_of.get(i) for i in of}) > 1:
            yield of, f"{', '.join(of)} belong to one order but do not travel together."


def _weight(load, trips, units):
    for n, ps in trips:
        total = sum(units[p.item_id].weight_g for p in ps if p.item_id in units)
        if total > load.vehicle.max_load_g:
            yield [], f"Trip {n} carries {total} g, over the limit of {load.vehicle.max_load_g} g."


def _blocks_door(c: Placement, b: Placement) -> bool:
    """True if c stands between b and the door, or on top of b."""
    in_the_way = (c.position_mm[0] + c.size_mm[0] > b.position_mm[0] + b.size_mm[0]
                  and _shared(b, c, 1) > 0 and _shared(b, c, 2) > 0)
    on_top = c.position_mm[2] >= b.position_mm[2] + b.size_mm[2] and _shared(b, c, 0) > 0 and _shared(b, c, 1) > 0
    return in_the_way or on_top


def _access(trips):
    for n, ps in trips:
        if sorted(p.step for p in ps) != list(range(1, len(ps) + 1)):
            yield [], f"The steps of trip {n} are not numbered 1 to {len(ps)}."
        for a, b in combinations(ps, 2):
            first, second = (a, b) if a.step < b.step else (b, a)
            if _blocks_door(first, second):
                yield [first.item_id, second.item_id], f"{first.item_id} is in the way when {second.item_id} goes in."


def _stops(trips, units):
    """At each stop, no box for a later stop may be in the way."""
    for _, ps in trips:
        for a, b in combinations(ps, 2):
            if a.item_id not in units or b.item_id not in units:
                continue
            early, late = (a, b) if units[a.item_id].stop < units[b.item_id].stop else (b, a)
            if units[early.item_id].stop < units[late.item_id].stop and _blocks_door(late, early):
                yield [early.item_id, late.item_id], f"{late.item_id} blocks {early.item_id}, which comes out first."
