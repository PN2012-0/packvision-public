"""Finish a box that was packed differently from the plan, lifting out as few items as possible.

Items a scan found in place stay fixed. A misplaced item may also stay where it was measured
if everything else can still be packed around it. Each candidate goes through `check`, the
independent verifier, before it counts. Positions of misplaced items are camera estimates.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from itertools import combinations
from time import perf_counter

from backend.models import (BoxType, Claim, Move, MovePlan, PackedBox, PackingPlan, Placement, Product, RecoveryRequest,
                            ScanSummary, Verification)
from backend.packing import cpsat, heuristic
from backend.packing.geometry import Item, Placed, make_item

SNAP_MM = 15  # a measured place may be corrected by this much, plus its uncertainty
LEVEL_MM = 30  # height difference a scan can overlook
MAX_TRIES = 400
EXACT_LIMIT = 12
Check = Callable[[PackingPlan], Verification]


@dataclass
class State:
    """One loaded item as it is now."""

    placed: Placed
    known: bool  # seen by a scan
    wrong: str | None  # why it does not match the plan
    can_stay: bool


def recover(plan: PackingPlan, box_index: int, box: BoxType, products: Mapping[str, Product],
            scan: ScanSummary, request: RecoveryRequest, check: Check, recovery_id: str, new_plan_id: str,
            seconds: float = 8) -> tuple[MovePlan, PackingPlan | None]:
    started = perf_counter()
    deadline = started + seconds
    planned = {p.item_id: p for p in plan.boxes[box_index].placements}
    item_of = {i: make_item(i, products[i.rsplit("#", 1)[0]]) for i in planned}
    states = _states(planned, item_of, box, scan)
    strangers = [i for i in scan.items if i.status == "unexpected"]
    lost = [i.item_id for i in scan.items if i.status == "missing"]
    wrong = [i for i, s in states.items() if s.wrong]

    def result(outcome: str, message: str, notes=(), **more) -> MovePlan:
        return MovePlan(**{
            "id": recovery_id, "old_plan_id": plan.id, "box_index": box_index, "new_plan_id": None,
            "outcome": outcome, "message": message, "notes": list(notes), "kept": [], "moves": [], "items_moved": 0,
            "fewest_proven": False, "physical": [_placement(s.placed, n) for n, s in enumerate(states.values(), 1)],
            **more})

    if gone := sorted(set(request.unavailable) & set(planned)):
        return result("impossible", f"The order cannot be completed without {', '.join(gone)}. "
                                    "Get a replacement, or make a new order without it."), None
    if not (wrong or lost or strangers):
        return result("nothing_to_do", "The scans show no confirmed error, so nothing has to be moved."), None

    locked = [i for i in request.locked if i in states]
    for i in locked:
        if not states[i].can_stay:
            return result("impossible", f"{i} was marked as fixed, but no valid plan can leave it as it is: "
                                        f"{states[i].wrong}"), None

    def attempt(kept: list[Placed], rest: list[Item], exact: bool) -> tuple[PackingPlan | None, bool]:
        """A verified plan around the kept items, and whether failure is proven."""
        for layout in _layouts(kept, rest, planned, box, exact, deadline):
            candidate = _new_plan(plan, box_index, kept, layout, new_plan_id, started)
            verdict = check(candidate)
            if verdict.valid:
                return candidate.model_copy(update={"verification": verdict}), False
        if not exact:
            return None, False
        return None, cpsat.prove_impossible(rest, box, max(0.0, min(2.0, deadline - perf_counter())), fixed=kept)

    must = _with_items_on_top({i for i, s in states.items() if not s.can_stay}, states)
    if blocked := [i for i in locked if i in must]:
        below = next(i for i, s in states.items() if not s.can_stay)
        return result("impossible", f"{blocked[0]} was marked as fixed, but it lies on {below}, which has to come out."), None
    choices = _choices(must, states, set(locked))
    exact = len(planned) <= EXACT_LIMIT
    ruled_out: dict[int, bool] = {}  # number of items moved -> every such choice proven impossible
    found, moved = None, set()
    for moved in choices:
        if perf_counter() > deadline:
            ruled_out[len(moved)] = False
            break
        kept = [s.placed for i, s in states.items() if i not in moved]
        rest = [item_of[i] for i in planned if i not in states or i in moved]
        found, last_proven = attempt(kept, rest, exact)
        if found:
            break
        # A failed set of the same size does not matter for "fewest", only smaller ones do.
        ruled_out[len(moved)] = ruled_out.get(len(moved), True) and last_proven

    if not found:
        fixed = f" while {', '.join(locked)} stay{'s' if len(locked) == 1 else ''} in place" if locked else ""
        if ruled_out and all(ruled_out.values()):
            return result("impossible", f"No valid arrangement exists for this box{fixed}, as measured. "
                                        "Every option was ruled out by the exact solver."), None
        return result("not_found", f"No valid arrangement was found{fixed}. This does not prove that none exists. "
                                   "Try again with fewer fixed items, or empty the box and pack it again."), None

    # Fewest is certain if no smaller choice existed or every smaller one was ruled out.
    proven = len(moved) == len(must) or (
        len(choices) < MAX_TRIES and all(ok for size, ok in ruled_out.items() if size < len(moved)))
    kept_ids = [i for i in states if i not in moved]
    assumed = [i for i in kept_ids if not states[i].known]
    notes = []
    stay = [i for i in kept_ids if states[i].wrong]
    if stay:
        notes.append(f"{', '.join(stay)} can stay where the camera measured it; the other items are planned around it.")
    if assumed:
        notes.append(f"No photo confirmed {', '.join(assumed)}. The plan assumes they are in place, so check by eye.")
    if not proven:
        notes.append("Moving fewer items was tried without success, but not ruled out.")
    final = {p.item_id: p for p in found.boxes[box_index].placements}
    turned_over = [i for i, p in final.items() if p.orientation[2] != planned[i].orientation[2]]
    if turned_over:
        notes.append(f"{', '.join(turned_over)} now stands on another side. Move its marker to the new top.")
    if strangers:
        notes.append("Items that do not belong in this box come out first. They are not counted as moved.")
    moves = _moves(strangers, moved, states, final, planned, lost, kept_ids)
    count = len(moved)
    text = ("No loaded item has to be moved." if not count
            else f"{count} loaded item{'s' if count > 1 else ''} must be lifted out.")
    return result("recovered", f"The revised arrangement passed every independent check. {text}", notes,
                  new_plan_id=new_plan_id, kept=[i for i in kept_ids if states[i].known], assumed=assumed,
                  moves=moves, items_moved=count, fewest_proven=proven), found


def _states(planned: Mapping[str, Placement], item_of: Mapping[str, Item], box: BoxType,
            scan: ScanSummary) -> dict[str, State]:
    top_layer = scan.latest.layer if scan.latest else -1
    layer_of = {i: s.index for s in scan.layers for i in s.item_ids}
    status = {i.item_id: i for i in scan.items if i.item_id in planned}
    states: dict[str, State] = {}
    seen = ("correct", "misplaced", "wrong_orientation")
    loaded = [i for i in sorted(planned, key=lambda i: planned[i].step)
              if status[i].status in seen or (status[i].status != "missing" and layer_of[i] <= top_layer)]
    for i in loaded:
        if status[i].status not in seen[1:]:
            p = planned[i]
            states[i] = State(Placed(item_of[i], p.orientation, p.position_mm, p.size_mm),
                              status[i].status == "correct", None, True)
    steady = [s.placed for s in states.values()]
    for i in loaded:
        s, p = status[i], planned[i]
        if s.status not in seen[1:]:
            continue
        orientation, size = p.orientation, p.size_mm
        if s.turned:
            orientation, size = orientation[1] + orientation[0] + orientation[2], (size[1], size[0], size[2])
        raw = tuple(max(0, min(round(c - d / 2), limit - d)) for c, d, limit in zip(s.seen_mm, size, box.inner_mm))
        inside = min(raw) >= 0
        raw = (max(raw[0], 0), max(raw[1], 0))
        # If the marker looks the planned distance away, items higher than that are on top of it, not under it.
        under = [q for q in steady if q.at[2] + q.size[2] <= p.position_mm[2] + LEVEL_MM] if s.level_ok else steady
        z = _rest_height(raw, size, under)
        straight = s.angle_deg is not None and min(s.angle_deg, abs(90 - s.angle_deg)) <= 8
        spot = _snap(raw, z, size, steady, SNAP_MM + round(s.uncertainty_mm or 0)) if inside and straight else None
        fits = (spot is not None and bool(s.level_ok) and abs(z - p.position_mm[2]) <= LEVEL_MM
                and z + size[2] <= box.inner_mm[2] and (orientation, size) in item_of[i].options)
        states[i] = State(Placed(item_of[i], orientation, (*(spot or raw), z), size), True,
                          s.detail or "It is not where the plan says.", fits)
        steady.append(states[i].placed)
    return states


def _overlap(at, size, q: Placed, axis: int) -> int:
    return min(at[axis] + size[axis], q.at[axis] + q.size[axis]) - max(at[axis], q.at[axis])


def _rest_height(xy, size, others: list[Placed]) -> int:
    """Height of what is below, ignoring slight overlaps that come from measurement error."""
    return max((q.at[2] + q.size[2] for q in others
                if min(_overlap(xy, size, q, 0), _overlap(xy, size, q, 1)) > SNAP_MM), default=0)


def _snap(xy, z: int, size, others: list[Placed], reach: int) -> tuple[int, int] | None:
    """The nearest place that touches rather than overlaps its neighbours."""
    level = [q for q in others if min(z + size[2], q.at[2] + q.size[2]) > max(z, q.at[2])]
    options = [{xy[a], *(q.at[a] + q.size[a] for q in level), *(q.at[a] - size[a] for q in level)} for a in (0, 1)]
    best = None
    for x in options[0]:
        for y in options[1]:
            away = max(abs(x - xy[0]), abs(y - xy[1]))
            if x < 0 or y < 0 or away > reach or (best and away >= best[0]):
                continue
            if all(min(_overlap((x, y), size, q, 0), _overlap((x, y), size, q, 1)) <= 0 for q in level):
                best = away, (x, y)
    return best[1] if best else None


def _with_items_on_top(out: set[str], states: Mapping[str, State]) -> set[str]:
    """Lifting an item out means first lifting out whatever lies above it."""
    out = set(out)
    grown = True
    while grown:
        grown = False
        for i, s in states.items():
            p = s.placed
            if i not in out and any(
                    p.at[2] >= states[o].placed.at[2] + states[o].placed.size[2]
                    and min(_overlap(p.at, p.size, states[o].placed, a) for a in (0, 1)) > 0 for o in out):
                out.add(i)
                grown = True
    return out


def _choices(must: set[str], states: Mapping[str, State], locked: set[str]) -> list[set[str]]:
    """Sets of items to lift out, smallest first, misplaced items before correct ones."""
    others = sorted((i for i in states if i not in must and i not in locked), key=lambda i: not states[i].wrong)
    choices: list[set[str]] = []
    for count in range(len(others) + 1):
        for extra in combinations(others, count):
            out = _with_items_on_top(must | set(extra), states)
            if not out & locked and out not in choices:
                choices.append(out)
            if len(choices) >= MAX_TRIES:
                break
        if len(choices) >= MAX_TRIES:
            break
    everything = _with_items_on_top(must | set(others), states)
    if not everything & locked and everything not in choices:
        choices.append(everything)
    return sorted(choices, key=lambda c: (len(c), sum(not states[i].wrong for i in c)))


def _layouts(kept: list[Placed], rest: list[Item], planned: Mapping[str, Placement], box: BoxType,
             exact: bool, deadline: float):
    """Arrangements of the remaining items, from least to most different from the plan."""
    yield [Placed(i, planned[i.id].orientation, planned[i.id].position_mm, planned[i.id].size_mm) for i in rest]
    upright = [_same_way_up(i, planned[i.id].orientation) for i in rest]
    for items in (upright, rest):
        if packed := heuristic.pack_all(items, box, kept):
            yield packed[len(kept):]
    left = deadline - perf_counter()
    if exact and left > 0 and (packed := cpsat.find_layout(rest, box, min(2.0, left), fixed=kept)):
        yield packed[len(kept):]


def _same_way_up(item: Item, orientation: str) -> Item:
    keep = [n for n, (name, _) in enumerate(item.options) if name[2] == orientation[2]]
    return replace(item, options=tuple(item.options[n] for n in keep),
                   max_on_top=tuple(item.max_on_top[n] for n in keep)) if keep else item


def _placement(p: Placed, step: int) -> Placement:
    return Placement(item_id=p.item.id, position_mm=p.at, size_mm=p.size, orientation=p.orientation, step=step)


def _new_plan(plan: PackingPlan, box_index: int, kept: list[Placed], layout: list[Placed], new_id: str,
              started: float) -> PackingPlan:
    """Kept items come first in the loading order, because they are already in the box."""
    def low(p: Placed):
        return p.at[2], p.at[1], p.at[0]
    order = sorted(kept, key=low) + sorted(layout, key=low)
    boxes = list(plan.boxes)
    boxes[box_index] = PackedBox(box_type_id=boxes[box_index].box_type_id,
                                 placements=[_placement(p, n) for n, p in enumerate(order, 1)])
    return plan.model_copy(update={
        "id": new_id, "parent_plan_id": plan.id, "boxes": boxes, "method": "replan", "claim": Claim.FEASIBLE,
        "solve_ms": round((perf_counter() - started) * 1000), "verification": None,
        "notes": [f"Corrected after a photo check of box {box_index + 1}. The boxes and their price are unchanged."]})


def _moves(strangers, moved: set[str], states: Mapping[str, State], final: Mapping[str, Placement],
           planned: Mapping[str, Placement], lost: list[str], kept: list[str]) -> list[Move]:
    moves = [Move(item_id=s.item_id, action="remove", reason=s.detail) for s in strangers]
    for i in sorted(moved, key=lambda i: (-states[i].placed.at[2], -states[i].placed.item.volume)):
        s = states[i]
        moves.append(Move(item_id=i, action="remove", from_mm=s.placed.at, size_mm=s.placed.size,
                          orientation=s.placed.orientation,
                          reason=s.wrong or "It is in the way of an item that has to be corrected."))
    for i, p in sorted(final.items(), key=lambda e: e[1].step):
        if i in kept:
            continue
        same = (p.position_mm, p.orientation) == (planned[i].position_mm, planned[i].orientation)
        place = "its planned place" if same else "a new place that fits the items already in the box"
        moves.append(Move(
            item_id=i, action="place", from_mm=states[i].placed.at if i in states else None, to_mm=p.position_mm,
            size_mm=p.size_mm, orientation=p.orientation,
            reason=(f"It was missing. It goes in {place}." if i in lost else f"It goes back in {place}." if i in states
                    else f"It was not loaded yet. It goes in {place}.")))
    return moves
