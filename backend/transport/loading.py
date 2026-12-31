"""Load packed boxes into a vehicle through its rear door, last stop first.

Uses the same placement search as the packer, with one extra rule: when a box goes in, nothing
already loaded may stand between it and the door. Boxes come out in the reverse order, and every
box for a later stop goes in before those for earlier stops, so no stop is blocked by a later one.
All boxes of one order go into the same trip, one after the other, or the whole order stays behind.
Axes: x runs from the front wall to the door, y across, z up.
"""
import random
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from time import perf_counter

from backend.models import BoxType, LoadBoxes, LoadUnit, PackingPlan, Placement, Product, Vehicle, VehicleLoad
from backend.models.strength import box_carries_g
from backend.packing import heuristic
from backend.packing.geometry import Item, Placed
from backend.packing.steady import Steady
from backend.transport.layers import walls

MAX_TRIPS = 30
SECONDS, SECONDS_PER_BOX, MOST_SECONDS = 5, 0.1, 30  # for making a load steadier. Small loads need far less
GOOD_ENOUGH = 12  # full loads that are compared for how steady they are
# Fill the vehicle from the front wall towards the door. Columns are x, y, z, x end, y end, z end.
RULES = ((3, 5, 1, 0), (0, 5, 1, 3), (3, 2, 1, 0), (0, 1, 2, 3))
ORDERS = (
    lambda i: -i.volume,
    lambda i: (-i.size[0] * i.size[1], -i.size[2]),
    lambda i: (-i.size[2], -i.volume),
    lambda i: -i.weight,
)

# Careful loads: the floor first, or wall by wall.
STEADY_RULES = ((2, 3, 1, 0), (3, 2, 1, 0), (3, 5, 1, 0), (0, 2, 1, 3))
STEADY_ORDERS = (
    lambda i: (-i.size[0] * i.size[1], -i.weight),
    lambda i: (-i.weight, -i.volume),
    lambda i: (-i.size[2], -i.size[0] * i.size[1]),
    lambda i: -i.volume,
)
REACH_MM = 300
FAR = 3  # penalty for each box that is behind boxes of a later stop
APART = 0.3  # penalty for each metre that the boxes of one order are spread


def units_of(plan: PackingPlan, stop: int, boxes: Mapping[str, BoxType], products: Mapping[str, Product],
             prefix: str) -> list[LoadUnit]:
    """The outside size and full weight of every packed box in a plan."""
    units = []
    for n, b in enumerate(plan.boxes, 1):
        box = boxes[b.box_type_id]
        inside = [products[p.item_id.rsplit("#", 1)[0]] for p in b.placements]
        fragile = any(p.fragile for p in inside)
        units.append(LoadUnit(id=f"{prefix}-{n}", plan_id=plan.id, box_type_id=box.id, size_mm=box.outer_mm,
                              weight_g=box.tare_g + sum(p.weight_g for p in inside), stop=stop, box_index=n - 1,
                              max_on_top_g=box_carries_g(box, fragile), fragile=fragile))
    return units


def units_typed(typed: Sequence[LoadBoxes], boxes: Mapping[str, BoxType]) -> list[LoadUnit]:
    """Boxes that someone counted instead of planned. Without a weight they count as full."""
    return [LoadUnit(id=f"T{n}-{k}", plan_id=None, box_type_id=t.box_type_id, size_mm=boxes[t.box_type_id].outer_mm,
                     weight_g=typed_weight(t, boxes[t.box_type_id]), stop=t.stop, order_name=t.order_name, fragile=t.fragile,
                     max_on_top_g=box_carries_g(boxes[t.box_type_id], t.fragile))
            for n, t in enumerate(typed, 1) for k in range(1, t.count + 1)]


def typed_weight(typed: LoadBoxes, box: BoxType) -> int:
    return typed.weight_g or box.tare_g + box.max_load_g


def loading_space(vehicle: Vehicle) -> Vehicle:
    """The vehicle with its height cut off at the loading limit."""
    x, y, z = vehicle.inner_mm
    return vehicle.model_copy(update={"inner_mm": (x, y, min(z, vehicle.max_height_mm or z))})


def to_items(units: Sequence[LoadUnit], vehicle: Vehicle) -> list[Item]:
    # Boxes stay upright, so what is inside does not tip over.
    return [Item(u.id, u.size_mm, u.weight_g, u.fragile, _turns(u.size_mm), u.max_on_top_g if vehicle.stacking else 0)
            for u in units]


def why_left(unit: LoadUnit, vehicle: Vehicle, trips: Sequence[VehicleLoad], units: Sequence[LoadUnit]) -> str:
    """The plain reason why a box is in no trip."""
    own = _why_alone(unit, vehicle)
    if own:
        return own
    order = [u for u in units if u.group == unit.group]
    if any(_why_alone(u, vehicle) for u in order):
        return "Another box of the same order does not fit, and an order travels together."
    weight = sum(u.weight_g for u in order)
    if len(order) > 1 and weight > vehicle.max_load_g:
        return (f"The {len(order)} boxes of this order weigh {weight / 1000:.1f} kg together, more than the vehicle may carry "
                "in one trip, and an order travels together.")
    if trips and all(t.weight_used * vehicle.max_load_g + weight > vehicle.max_load_g for t in trips):
        return "The vehicle's weight limit would be exceeded."
    if len(order) > 1:
        return f"No arrangement was found with room for all {len(order)} boxes of this order in one trip."
    return "No free place was found for it that follows every loading rule."


def _why_alone(unit: LoadUnit, vehicle: Vehicle) -> str:
    space = loading_space(vehicle).inner_mm
    if not any(all(s <= limit for s, limit in zip(size, space)) for _, size in _turns(unit.size_mm)):
        return (f"It is too big: {' × '.join(map(str, unit.size_mm))} mm does not fit in a loading space of "
                f"{' × '.join(map(str, space))} mm.")
    if unit.weight_g > vehicle.max_load_g:
        return f"It weighs {unit.weight_g / 1000:.1f} kg, more than the vehicle may carry."
    return ""


def load_vehicles(units: Sequence[LoadUnit], vehicle: Vehicle, most_trips: int = MAX_TRIPS, seconds: float | None = None,
                  ) -> tuple[list[VehicleLoad], list[str]]:
    """Loads for one or more trips, and the ids of boxes that fit in no trip.

    First finds how few trips are possible. Then looks for steadier and lower loads that need no more trips,
    for about `seconds`. With 0 seconds, any valid load will do."""
    if seconds is None:
        seconds = min(MOST_SECONDS, SECONDS + SECONDS_PER_BOX * len(units))
    stop_of = {u.id: u.stop for u in units}
    group_of = {u.id: u.group for u in units}
    items, space = to_items(units, vehicle), loading_space(vehicle)
    trips, left = _trips(items, most_trips, lambda rest: _best(rest, stop_of, group_of, space, 1))
    if seconds > 0:
        end = perf_counter() + seconds
        several = len(trips) > 1
        trips, left = _steadier(items, trips, left, stop_of, group_of, space, most_trips, end - several * seconds / 2)
        if several:  # now that each trip has its boxes, use the whole floor of each vehicle
            now = perf_counter()
            trips = [_steadier([p.item for p in t], [t], [], stop_of, group_of, space, 1, now + (end - now) * n / len(trips))[0][0]
                     for n, t in enumerate(trips, 1)]
    return [describe(t, vehicle) for t in trips], [i.id for i in left]


def _trips(items: list[Item], most: int, find) -> tuple[list[list[Placed]], list[Item]]:
    trips = []
    while items and len(trips) < most:
        best = find(items)
        if not best:
            break
        trips.append(best)
        done = {p.item.id for p in best}
        items = [i for i in items if i.id not in done]
    return trips, items


def _steadier(items: list[Item], trips: list[list[Placed]], left: list[Item], stop_of: Mapping[str, int],
              group_of: Mapping[str, str], space: Vehicle, most_trips: int, deadline: float,
              ) -> tuple[list[list[Placed]], list[Item]]:
    """The steadiest loads found that need no more trips and leave no more behind than `trips` and `left`."""
    def score(some: list[list[Placed]]) -> float:
        return sum(_penalty(t, group_of, stop_of, space) for t in some)

    best = score(trips)
    for careful in ("always", "when possible", "a little"):
        worked = 0
        for top in _heights(items, space, len(trips)):
            lower = space.model_copy(update={"inner_mm": (*space.inner_mm[:2], top)})
            now, rest = _trips(items, most_trips,
                               lambda some: _steadiest(some, stop_of, group_of, lower, careful, deadline))
            fits = (len(rest), len(now)) <= (len(left), len(trips))
            if fits:
                points = score(now)
                if (len(rest), len(now), points) < (len(left), len(trips), best):
                    trips, left, best = now, rest, points
                worked += 1
            # The full height comes first: if that is too low, all others are.
            if perf_counter() > deadline or worked == 3 or not worked:
                break
        if worked or perf_counter() > deadline:
            return trips, left
    # Too full for careful loading: take the steadiest of several loads.
    now, rest = _trips(items, most_trips, lambda some: _best(some, stop_of, group_of, space, GOOD_ENOUGH, deadline))
    return (now, rest) if (len(rest), len(now), score(now)) < (len(left), len(trips), best) else (trips, left)


def _heights(items: list[Item], space: Vehicle, trips: int) -> list[int]:
    """Loading heights to try: the full height, then from low to high."""
    x, y, z = space.inner_mm
    least = max(sum(i.volume for i in items) / (x * y * max(1, trips)), max((min(s[2] for _, s in i.options) for i in items), default=0))
    return [z, *sorted({round(least * k) for k in (1.1, 1.35, 1.7, 2.2) if least * k < z})]


def _penalty(placed: list[Placed], group_of: Mapping[str, str], stop_of: Mapping[str, int], space: Vehicle) -> float:
    steady = Steady.of([(p.at, p.size, p.item.weight) for p in placed], space.inner_mm[1])
    return steady.penalty() + _spread(placed, group_of) / 1000 * APART + _far(placed, stop_of) * FAR


def _far(placed: list[Placed], stop_of: Mapping[str, int]) -> int:
    """Boxes that someone must reach over boxes of a later stop for, or climb in for."""
    ends = [(stop_of[p.item.id], p.at[0] + p.size[0]) for p in placed]
    return sum(any(later > stop and x > end + REACH_MM for later, x in ends) for stop, end in ends)


def _steadiest(items: list[Item], stop_of: Mapping[str, int], group_of: Mapping[str, str], space: Vehicle,
               careful: heuristic.Careful, deadline: float) -> list[Placed]:
    """The careful attempt that loads the most. Among equals, the steadiest."""
    best, score, full = [], (0, 0.0), 0
    rounds = [(key, rule) for rule in STEADY_RULES for key in STEADY_ORDERS]
    if careful != "always":  # a full vehicle: try everything that uses the space well
        rounds += [(key, rule) for key in ORDERS for rule in RULES]
    several = len({group_of[i.id] for i in items}) < len(items)
    for key, rule in rounds[:len(rounds) if len(items) <= 130 else 8]:
        orders = [_by_order(items, key, stop_of, group_of)]
        if several:
            orders.append(sorted(items, key=lambda i: (-stop_of[i.id], key(i))))
        for n, order in enumerate(orders):
            placed = heuristic.fill(order, space, rule, clear_path=True, group_of=None if n else group_of, careful=careful)
            if n and len(placed) < len(items):
                continue  # mixing the orders only works when everything fits
            volume = _volume(placed)
            full += len(placed) == len(items)
            if volume >= score[0]:
                now = volume, -_penalty(placed, group_of, stop_of, space)
                if now > score or not best:
                    best, score = placed, now
        if full >= (16 if len(items) <= 60 else 4) or best and perf_counter() > deadline:
            break
    return best


def _by_order(items: list[Item], key, stop_of: Mapping[str, int], group_of: Mapping[str, str]) -> list[Item]:
    """Order by order, starting with the order whose first box would come first."""
    groups = defaultdict(list)
    for i in items:
        groups[group_of[i.id]].append((key(i), i))
    first = {g: (-stop_of[of[0][1].id], min(k for k, _ in of), g) for g, of in groups.items()}
    return [i for g in sorted(groups, key=first.get) for _, i in sorted(groups[g], key=lambda e: e[0])]


def _turns(size) -> tuple:
    x, y, z = size
    return (("lwh", (x, y, z)),) if x == y else (("lwh", (x, y, z)), ("wlh", (y, x, z)))


def _volume(placed: list[Placed]) -> int:
    return sum(p.item.volume for p in placed)


def _best(items: list[Item], stop_of: Mapping[str, int], group_of: Mapping[str, str], vehicle: Vehicle, enough: int,
          deadline: float = float("inf")) -> list[Placed]:
    """The attempt that loads the most. Among equals, the steadiest.

    Stops after `enough` loads that hold everything."""
    best, score, full = [], (0, 0.0), 0
    for placed in _attempts(items, stop_of, group_of, vehicle):
        now = _volume(placed), -_penalty(placed, group_of, stop_of, vehicle)
        if now > score:
            best, score = placed, now
        full += len(placed) == len(items)
        if full == enough or best and perf_counter() > deadline:
            break
    return best


def _spread(placed: list[Placed], group_of: Mapping[str, str]) -> int:
    """How far the boxes of each order reach along the vehicle, across it and up, added up."""
    of = defaultdict(list)
    for p in placed:
        of[group_of[p.item.id]].append(p)
    return sum(max(p.at[a] + p.size[a] for p in ps) - min(p.at[a] for p in ps) for ps in of.values() for a in range(3))


def _attempts(items: list[Item], stop_of: Mapping[str, int], group_of: Mapping[str, str], vehicle: Vehicle):
    def go(key, rule, some=items):
        order = _by_order(some, key, stop_of, group_of)
        return heuristic.fill(order, vehicle, rule, clear_path=True, group_of=group_of)
    rng = random.Random(0)  # fixed seed: the same boxes always give the same load
    shuffles = 12 if len(items) <= 40 else 2 if len(items) <= 100 else 0
    keys = [(key, rule) for key in ORDERS for rule in RULES]
    keys += [(lambda i: -i.volume * rng.uniform(0.5, 1.5), RULES[n % len(RULES)]) for n in range(shuffles)]
    for key, rule in keys:
        yield go(key, rule)
    # Mixing the orders can use the space better. Only useful when it holds everything.
    if len(set(group_of[i.id] for i in items)) < len(items):
        for key in ORDERS:
            for rule in RULES:
                order = sorted(items, key=lambda i: (-stop_of[i.id], key(i)))
                placed = heuristic.fill(order, vehicle, rule, clear_path=True)
                if len(placed) == len(items):
                    yield placed
    # Turning every box the same way can use the width better than choosing for each box.
    for side in (0, 1):
        same = [replace(i, options=(i.options[min(side, len(i.options) - 1)],)) for i in items]
        for key in ORDERS[:2]:
            for rule in RULES[:3]:
                yield go(key, rule, same)


def describe(placed: list[Placed], vehicle: Vehicle) -> VehicleLoad:
    x, y, z = vehicle.inner_mm
    found = walls([Placement(item_id=p.item.id, position_mm=p.at, size_mm=p.size, orientation=p.orientation, step=n)
                   for n, p in enumerate(placed, 1)])
    weight = sum(p.item.weight for p in placed)
    centre = tuple(round(sum((p.at[a] + p.size[a] / 2) * p.item.weight for p in placed) / weight, 1) for a in range(3))
    return VehicleLoad(
        centre_mm=centre, placements=[p for wall in found for p in wall], layers=[[p.item_id for p in wall] for wall in found],
        space_used=round(_volume(placed) / (x * y * z), 4),
        weight_used=round(weight / vehicle.max_load_g, 4))
