"""Mistakes in a tray with one layer: which pieces have to move, and what simpler methods would do.

A tray is a grid of cells. Every piece is a rectangle (x, y, w, h) in whole cells; x and y are its corner nearest the
origin. The first pieces of the list are already in the tray, some of them in a wrong place. The others still have to go in.

`solve` is exact: it tries moving 0 pieces, then 1, then 2. PackVision's own correction feature gets the same case in
`ask_packvision`, so that the two can be compared.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import combinations
from time import perf_counter

from ortools.sat.python import cp_model

from backend.models import (BoxType, Order, OrderLine, PackedBox, PackingPlan, Placement, Product, RecoveryRequest, ScanItem,
                            ScanLayer, ScanReport, ScanSummary, Verification)
from backend.replan import recover

Rect = tuple[int, int, int, int]
HEIGHT_MM = 100
WEIGHT_G = 100
Check = Callable[[PackingPlan, Order, Mapping[str, Product], Mapping[str, BoxType]], Verification]


@dataclass(frozen=True)
class Case:
    width: int
    height: int
    cell_mm: int
    names: tuple[str, ...]
    plan: tuple[Rect, ...]  # where every piece belongs
    loaded: tuple[Rect, ...]  # where the first pieces really are
    may_turn: bool

    @property
    def wrong(self) -> list[int]:
        return [i for i, r in enumerate(self.loaded) if r != self.plan[i]]

    def area(self, i: int) -> int:
        return self.plan[i][2] * self.plan[i][3]


@dataclass(frozen=True)
class Answer:
    moved: tuple[int, ...]  # pieces in the tray that have to move
    layout: tuple[Rect, ...]  # where everything ends up
    distance: int  # cells moved sideways plus cells moved up or down, for all moved pieces together
    proven: bool  # False: time ran out for a smaller choice, so fewer might be possible
    tried: int  # choices of pieces that were ruled out before


def arrange(case: Case, moved: set[int] | frozenset[int], shortest: bool = False, seconds: float = 5,
            effort: float | None = None) -> tuple[bool | None, tuple[Rect, ...]]:
    """Can everything fit while the pieces that are not in `moved` stay? None: time ran out.

    With `shortest`, the layout also has the smallest possible movement distance. `effort` limits the solver's own count
    of its work instead of the clock, so that a slow computer gets the same answer as a fast one.
    """
    m = cp_model.CpModel()
    corners, flat, upright, away = [], [], [], []
    for i, (_, _, w, h) in enumerate(case.plan):
        stays = i < len(case.loaded) and i not in moved
        if stays:
            shapes = [case.loaded[i][2:]]
        else:
            shapes = [(w, h), (h, w)] if case.may_turn and w != h else [(w, h)]
        x, y = m.new_int_var(0, case.width, ""), m.new_int_var(0, case.height, "")
        chosen = [m.new_bool_var("") for _ in shapes]
        m.add_exactly_one(chosen)
        for (a, b), on in zip(shapes, chosen):
            m.add(x + a <= case.width).only_enforce_if(on)
            m.add(y + b <= case.height).only_enforce_if(on)
            flat.append(m.new_optional_fixed_size_interval_var(x, a, on, ""))
            upright.append(m.new_optional_fixed_size_interval_var(y, b, on, ""))
        if stays:
            m.add(x == case.loaded[i][0])
            m.add(y == case.loaded[i][1])
        elif shortest and i < len(case.loaded):
            for v, start, limit in ((x, case.loaded[i][0], case.width), (y, case.loaded[i][1], case.height)):
                d = m.new_int_var(0, limit, "")
                m.add_abs_equality(d, v - start)
                away.append(d)
        corners.append((x, y, shapes, chosen))
    m.add_no_overlap_2d(flat, upright)
    if away:
        m.minimize(sum(away))
    solver = cp_model.CpSolver()
    if effort is None:
        solver.parameters.max_time_in_seconds = max(0.01, seconds)
    else:
        solver.parameters.max_deterministic_time = effort
    solver.parameters.num_workers = 1  # small problems: more threads only add waiting
    status = solver.solve(m)
    if status == cp_model.INFEASIBLE:
        return False, ()
    if status != cp_model.OPTIMAL and (status != cp_model.FEASIBLE or shortest):
        return None, ()
    return True, tuple((solver.value(x), solver.value(y), *next(s for s, c in zip(shapes, chosen) if solver.boolean_value(c)))
                       for x, y, shapes, chosen in corners)


def solve(case: Case, seconds: float = 20, shortest: bool = True) -> Answer | None:
    """The fewest pieces to move and, among those choices, the shortest way. None: time ran out.

    Lifting out every wrong piece always works, because the plan itself then fits. So the search ends.
    """
    end = perf_counter() + seconds
    proven, tried = True, 0
    for count in range(len(case.wrong) + 1):
        best: tuple[int, tuple[int, ...], tuple[Rect, ...]] | None = None
        unsure = False
        for moved in combinations(range(len(case.loaded)), count):
            fits, layout = arrange(case, set(moved), shortest, end - perf_counter())
            if fits is None:
                unsure = True
            elif not fits:
                tried += 1
            else:
                far = distance(case, moved, layout)
                if best is None or far < best[0]:
                    best = far, moved, layout
                if not shortest:
                    break
        if best:
            return Answer(best[1], best[2], best[0], proven and not (shortest and unsure), tried)
        proven = proven and not unsure
    return None


def distance(case: Case, moved, layout) -> int:
    return sum(abs(layout[i][a] - case.loaded[i][a]) for i in moved for a in (0, 1))


def simple_methods(case: Case, seconds: float = 20) -> dict[str, int | None]:
    """How many pieces each simple method lifts out. All of them know which pieces are wrong. None: time ran out."""
    end = perf_counter() + seconds
    out: set[int] = set()
    fits = arrange(case, out, seconds=end - perf_counter())[0]
    result = {"empty": len(case.loaded) if case.wrong else 0, "follow_plan": len(case.wrong),
              "keep_or_undo": None if fits is None else 0 if fits else len(case.wrong)}
    for i in sorted(case.wrong, key=lambda i: (case.area(i), i)):  # the smallest wrong piece first
        if fits or fits is None:
            break
        out.add(i)
        # The last step needs no search: with every wrong piece out, the plan fits.
        fits = len(out) == len(case.wrong) or arrange(case, out, seconds=end - perf_counter())[0]
    result["one_by_one"] = None if fits is None else len(out)
    return result


class Model:
    """The same case in PackVision's own terms: a box, products and a packing plan, in millimetres."""

    def __init__(self, case: Case):
        self.case = case
        size = (case.width * case.cell_mm, case.height * case.cell_mm, HEIGHT_MM)
        self.boxes = {"tray": BoxType(id="tray", name="Tray", inner_mm=size, outer_mm=size, tare_g=0, max_load_g=100_000,
                                      price_cents=0, stock=1)}
        self.products = {f"p{i}": Product(
            id=f"p{i}", name=n, size_mm=(r[2] * case.cell_mm, r[3] * case.cell_mm, HEIGHT_MM), weight_g=WEIGHT_G,
            keep_upright=True, allow_rotation=case.may_turn, shape="box") for i, (n, r) in enumerate(zip(case.names, case.plan))}
        self.order = Order(id="o", lines=[OrderLine(product_id=p, quantity=1) for p in self.products])

    def packing_plan(self, layout) -> PackingPlan:
        c = self.case
        return PackingPlan(id="plan", order_id="o", method="heuristic", boxes=[PackedBox(box_type_id="tray", placements=[
            Placement(item_id=f"p{i}#1", position_mm=(x * c.cell_mm, y * c.cell_mm, 0),
                      size_mm=(w * c.cell_mm, h * c.cell_mm, HEIGHT_MM),
                      orientation="lwh" if (w, h) == c.plan[i][2:] else "wlh", step=i + 1)
            for i, (x, y, w, h) in enumerate(layout)])])

    def check(self, layout, check: Check) -> Verification:
        return check(self.packing_plan(layout), self.order, self.products, self.boxes)


def ask_packvision(case: Case, check: Check, seconds: float = 8) -> Answer | None:
    """The answer of the correction feature that PackVision uses for real boxes. None: it found none."""
    model, plan = Model(case), None
    if not case.wrong:
        return Answer((), case.plan, 0, True, 0)
    plan = model.packing_plan(case.plan)
    items = []
    for i, planned in enumerate(plan.boxes[0].placements):
        if i >= len(case.loaded):
            items.append(ScanItem(item_id=planned.item_id, status="uncertain", confidence=0))
            continue
        x, y, w, h = case.loaded[i]
        turned = (w, h) != case.plan[i][2:]
        half = case.cell_mm / 2
        items.append(ScanItem(item_id=planned.item_id, seen_mm=((2 * x + w) * half, (2 * y + h) * half), uncertainty_mm=0,
                              status="correct" if i not in case.wrong else "wrong_orientation" if turned else "misplaced",
                              turned=turned, angle_deg=0, level_ok=True, confidence=1))
    ids = [i.item_id for i in items]
    # Two layers only so that the waiting pieces count as "not loaded yet" and not as "not seen".
    n = len(case.loaded)
    report = ScanReport(id="s", plan_id="plan", box_index=0, layer=0, items=items, created_at="", source="simulated",
                        markers_seen=[], reference_seen=[], fit_error_mm=0, camera_height_mm=(900, 900))
    scan = ScanSummary(plan_id="plan", box_index=0, status="errors", message="", items=items, latest=report,
                       layers=[ScanLayer(index=0, z_mm=0, item_ids=ids[:n], scanned=True),
                               ScanLayer(index=1, z_mm=0, item_ids=ids[n:], scanned=False)])
    moves, fixed = recover(plan, 0, model.boxes["tray"], model.products, scan, RecoveryRequest(),
                           lambda p: check(p, model.order, model.products, model.boxes), "r", "new", seconds=seconds)
    if fixed is None:
        return None
    at = {p.item_id: tuple(v // case.cell_mm for v in (*p.position_mm[:2], *p.size_mm[:2])) for p in fixed.boxes[0].placements}
    layout = tuple(at[i] for i in ids)
    moved = tuple(sorted(ids.index(m.item_id) for m in moves.moves if m.action == "remove"))
    return Answer(moved, layout, distance(case, moved, layout), moves.fewest_proven, 0)
