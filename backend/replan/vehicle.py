"""Correct a vehicle layer that was loaded differently from the plan, with little lifting.

Three ways are tried, from the least work to the most: equal boxes that changed places just change names,
misplaced boxes stay and the rest is planned around them, or the wrong boxes go back to their planned place.
This is not a proof that no way with less lifting exists.
"""
from collections.abc import Callable

from backend.models import LoadPlan, LoadScan, Placement, VehicleLoad, Verification
from backend.packing import heuristic
from backend.packing.geometry import Placed
from backend.transport import describe, loading_space, to_items
from backend.transport.layers import above, hides
from backend.transport.loading import ORDERS, RULES

Check = Callable[[LoadPlan], Verification]
SNAP_MM = 60


def correct_load(load: LoadPlan, scan: LoadScan, names: dict[str, str], tolerance: int, new_id: str,
                 check: Check) -> tuple[str, str, list[str], int, LoadPlan, list[str]]:
    """(outcome, message, steps, boxes lifted, plan to follow, notes)."""
    trip = load.trips[scan.trip]
    planned = {p.item_id: p for p in trip.placements}
    loaded = [i for stage in trip.layers[:scan.layer + 1] for i in stage]
    wrong = {i.unit_id: i for i in scan.items if i.status in ("misplaced", "wrong_orientation") and i.unit_id in loaded}
    missing = [i.unit_id for i in scan.items if i.status == "missing" and i.unit_id in loaded]
    strangers = [i for i in scan.items if i.status == "unexpected"]
    first = [f"Take out {i.name}. {i.detail}" for i in strangers]
    if not (wrong or missing or strangers):
        return "nothing_to_do", "The photo shows no confirmed mistake.", [], 0, load, []

    if not missing and wrong and (swap := _swapped(load, planned, wrong, tolerance)):
        new = _with(load, scan.trip, [p.model_copy(update={"item_id": swap.get(p.item_id, p.item_id)}) for p in trip.placements],
                    [[swap.get(i, i) for i in stage] for stage in trip.layers], new_id)
        if check(new).valid:
            who = " and ".join(names[i] for i in wrong)
            return ("new_plan", f"{who} changed places. They have the same size, weight and stop, so they can stay.",
                    first or ["Nothing has to be moved. Continue with the next layer."], 0, new, [])

    if wrong and (new := _around(load, scan, planned, loaded, wrong, missing, new_id, check)):
        now = {p.item_id: p for p in new.trips[scan.trip].placements}
        steps = first + [f"Leave {names[i]} where it is." for i in wrong] + [
            f"Load {names[i]}: {_place(now[i])}." for i in missing]
        return ("new_plan", "The misplaced boxes can stay. The rest of the load was planned again around them, and the new "
                            "plan passed every check.", steps, 0, new,
                ["The new places start from positions measured in the photo. Check that there is room before you push a box in."])

    # Lift out the wrong boxes and whatever stands in front of or on top of a place that is needed.
    at = {i: _seen(planned[i], wrong[i]) if i in wrong else planned[i] for i in loaded if i not in missing}
    out = set(wrong)
    grown = True
    while grown:
        grown = False
        needed = [at[i] for i in out] + [planned[i] for i in {*out, *missing}]
        for i, p in at.items():
            if i not in out and any(q.item_id != i and (hides(p, q) or above(p, q)) for q in needed):
                out.add(i)
                grown = True
    lift = sorted(out, key=lambda i: -planned[i].step)
    steps = first + [f"Take out {names[i]}{'' if i in wrong else ', because it is in the way'}." for i in lift]
    steps += [f"Load {names[p.item_id]}: {_place(p)}." for p in sorted((planned[i] for i in {*out, *missing}), key=lambda p: p.step)]
    count = len(lift)
    return ("put_back", "Follow these steps to match the plan again. " + (
        "No loaded box has to be lifted." if not count else f"{count} loaded box{'es' if count > 1 else ''} must be lifted."),
        steps, count, load, [])


def _swapped(load: LoadPlan, planned, wrong, tolerance: int) -> dict[str, str] | None:
    """Unit -> the unit now standing in its place, if the wrong boxes only traded places with equal ones."""
    unit = {u.id: u for u in load.units}
    now: dict[str, str] = {}
    for i, seen in wrong.items():
        if seen.status != "misplaced" or seen.seen_mm is None:
            return None
        for j in wrong:
            a, b, p = unit[i], unit[j], planned[j]
            middle = (p.position_mm[1] + p.size_mm[1] / 2, p.position_mm[2] + p.size_mm[2] / 2)
            if i != j and j not in now and \
                    (a.size_mm, a.weight_g, a.stop, a.max_on_top_g, a.fragile) == (b.size_mm, b.weight_g, b.stop, b.max_on_top_g, b.fragile) \
                    and p.orientation == planned[i].orientation and p.position_mm[0] == planned[i].position_mm[0] \
                    and max(abs(s - m) for s, m in zip(seen.seen_mm, middle)) <= tolerance:
                now[j] = i
                break
        else:
            return None
    return now


def _seen(p: Placement, item) -> Placement:
    if item.seen_mm is None:
        return p
    return p.model_copy(update={"position_mm": (p.position_mm[0], max(0, round(item.seen_mm[0] - p.size_mm[1] / 2)),
                                                max(0, round(item.seen_mm[1] - p.size_mm[2] / 2)))})


def _around(load: LoadPlan, scan: LoadScan, planned, loaded, wrong, missing, new_id: str, check: Check) -> LoadPlan | None:
    trip = load.trips[scan.trip]
    space = loading_space(load.vehicle)
    kept = {i: planned[i] for i in loaded if i not in wrong and i not in missing}
    for i, item in wrong.items():
        if item.status != "misplaced" or (item.uncertainty_mm or 0) > 2 * SNAP_MM:
            return None
        rough = _seen(planned[i], item)
        x, y, z = rough.position_mm
        _, dy, dz = rough.size_mm
        near = [p for p in kept.values() if p.position_mm[0] < x + rough.size_mm[0] and x < p.position_mm[0] + p.size_mm[0]]
        ys = {0, space.inner_mm[1] - dy, y, *(p.position_mm[1] + p.size_mm[1] for p in near), *(p.position_mm[1] - dy for p in near)}
        zs = {0, *(p.position_mm[2] + p.size_mm[2] for p in near)}
        spots = [(abs(a - y) + abs(b - z), a, b) for a in ys for b in zs if a >= 0 and a + dy <= space.inner_mm[1]
                 and b + dz <= space.inner_mm[2] and abs(a - y) <= SNAP_MM and abs(b - z) <= SNAP_MM
                 and not any(a < p.position_mm[1] + p.size_mm[1] and p.position_mm[1] < a + dy
                             and b < p.position_mm[2] + p.size_mm[2] and p.position_mm[2] < b + dz for p in near)]
        if not spots:
            return None
        _, a, b = min(spots)
        kept[i] = rough.model_copy(update={"position_mm": (x, a, b)})
    unit = {u.id: u for u in load.units}
    item_of = {i.id: i for i in to_items([unit[i] for i in planned], load.vehicle)}
    order_now = sorted(kept.values(), key=lambda p: p.step)
    start = [Placed(item_of[p.item_id], p.orientation, p.position_mm, p.size_mm) for p in order_now]
    rest = [item_of[i] for i in planned if i not in kept]
    for key in ORDERS:
        for rule in RULES:
            order = sorted(rest, key=lambda i: (-unit[i.id].stop, key(i)))
            placed = heuristic.fill(order, space, rule, clear_path=True, start=start)
            if len(placed) < len(planned):
                continue
            made = describe(placed, load.vehicle)
            # What is already loaded keeps its layers; new layers follow after them.
            now = {p.item_id: p for p in made.placements}
            stages = [[i for i in stage if i in kept] for stage in trip.layers[:scan.layer + 1]]
            stages = [s for s in stages if s] + [s for stage in made.layers if (s := [i for i in stage if i not in kept])]
            ordered = [now[i] for stage in stages for i in stage]
            new = _with(load, scan.trip, ordered, stages, new_id)
            if check(new).valid:
                return new
    return None


def _with(load: LoadPlan, trip: int, placements: list[Placement], stages: list[list[str]], new_id: str) -> LoadPlan:
    trips = list(load.trips)
    trips[trip] = VehicleLoad(
        placements=[p.model_copy(update={"step": n}) for n, p in enumerate(placements, 1)], layers=stages,
        space_used=trips[trip].space_used, weight_used=trips[trip].weight_used)
    return load.model_copy(update={"id": new_id, "trips": trips, "parent_load_id": load.id, "verification": None,
                                   "notes": ["Corrected after a photo check.", *load.notes]})


def _place(p: Placement) -> str:
    x, y, z = p.position_mm
    front, left = (f"against the {w}" if not mm else f"{mm} mm from the {w}" for mm, w in ((x, "front wall"), (y, "left wall")))
    return f"{front}, {left}, " + ("on the floor" if not z else f"{z} mm above the floor")
