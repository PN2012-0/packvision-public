"""Repeatable comparisons of three packing methods, from order to delivery cost.

Each method gets the same order, boxes, vehicle, distance and prices. A result counts only if
the packing plan and the vehicle load both pass independent verification.
"""
import random
import statistics
from collections.abc import Callable, Sequence
from time import perf_counter

from backend import __version__
from backend.experiments.benchmark import machine
from backend.models import (BoxType, CostSettings, LeftOut, LoadBoxes, LoadPlan, LoadUnit, MethodResult, MethodSummary, Order, OrderLine,
                            PackingPlan, Product, Study, StudyCase, StudyReport, StudyRequest, Vehicle)
from backend.packing import pack_order
from backend.packing.baselines import first_fit, one_per_box
from backend.transport import MAX_TRIPS, cost_of, load_vehicles, stability, units_of, units_typed, why_left
from backend.verifier import verify, verify_load

METHODS = ("one_per_box", "first_fit", "packvision")


def make_lines(products: list[Product], items: int, mix: str, seed: int) -> list[OrderLine]:
    """The same products, size, mix and seed always give the same order."""
    rng = random.Random(f"{mix}-{items}-{seed}")
    pool = sorted(products, key=lambda p: p.id)
    if mix == "one_product":
        pool = [rng.choice(pool)]
    elif mix == "bulky":
        by_volume = sorted(pool, key=lambda p: (-p.size_mm[0] * p.size_mm[1] * p.size_mm[2], p.id))
        pool = by_volume[:(len(by_volume) + 1) // 2]
    chosen = [rng.choice(pool).id for _ in range(items)]
    return [OrderLine(product_id=i, quantity=chosen.count(i)) for i in dict.fromkeys(chosen)]


def cases_of(request: StudyRequest, products: list[Product], order: Order | None) -> list[StudyCase]:
    if order:
        return [StudyCase(id="order", items=sum(line.quantity for line in order.lines), mix="saved order", seed=0,
                          lines=order.lines, results=[])]
    return [StudyCase(id=f"{mix}-{size}-{request.seed + n}", items=size, mix=mix, seed=request.seed + n,
                      lines=make_lines(products, size, mix, request.seed + n), results=[])
            for size in sorted(set(request.sizes)) for mix in dict.fromkeys(request.mixes)
            for n in range(request.repeats)]


def run_study(study: Study, on_progress: Callable[[str], None] = lambda _: None,
              cancelled: Callable[[], bool] = lambda: False) -> Study:
    """Fill in the results of every case. Stops between methods when cancelled, keeping finished cases."""
    products = {p.id: p for p in study.products}
    done: list[StudyCase] = []
    for n, case in enumerate(study.cases, 1):
        on_progress(f"Case {n} of {len(study.cases)}: {case.items} items, {case.mix.replace('_', ' ')}")
        order = Order(id="case", lines=case.lines)
        results = []
        for method in METHODS:
            if cancelled():
                return study.model_copy(update={"cases": done, "complete": False})
            results.append(run_method(method, order, products, study.boxes, study.vehicle,
                                      study.request.distance_km, study.settings, study.request.time_limit_s))
        done.append(case.model_copy(update={"results": results}))
    return study.model_copy(update={"cases": done, "complete": True})


def run_method(method: str, order: Order, products: dict[str, Product], boxes: list[BoxType], vehicle: Vehicle,
               distance_km: int, settings: CostSettings, time_limit_s: float) -> MethodResult:
    box_of = {b.id: b for b in boxes}
    started = perf_counter()
    if method == "packvision":
        plan = pack_order("case", order, products, boxes, time_limit_s)
    else:
        plan = (one_per_box if method == "one_per_box" else first_fit)("case", order, products, boxes)
    pack_ms = round((perf_counter() - started) * 1000, 2)

    def failed(problem: str) -> MethodResult:
        return MethodResult(method=method, ok=False, problem=problem, pack_ms=pack_ms)

    if not plan.boxes:
        return failed(" ".join(plan.notes) or "No arrangement was found.")
    plan = plan.model_copy(update={"verification": verify(plan, order, products, box_of)})
    if not plan.verification.valid:
        return failed("The packing plan failed verification.")
    load = make_load("case", "", [(plan, 1)], box_of, products, vehicle, distance_km, settings, quick=True)
    if load.not_loaded:
        return failed("Some boxes do not fit in the vehicle.")
    if not load.verification.valid:
        return failed("The vehicle load failed verification.")
    inside = sum(_volume(box_of[b.box_type_id].inner_mm) for b in plan.boxes)
    contents = sum(_volume(p.size_mm) for b in plan.boxes for p in b.placements)
    return MethodResult(
        method=method, ok=True, boxes=len(plan.boxes), trips=len(load.trips), costs=load.costs,
        space_used=round(contents / inside, 4), pack_ms=pack_ms, claim=plan.claim,
        vehicle_space_used=round(statistics.mean(t.space_used for t in load.trips), 4),
        vehicle_weight_used=round(statistics.mean(t.weight_used for t in load.trips), 4))


def make_load(load_id: str, created_at: str, sources: list[tuple[PackingPlan, int]], boxes: dict[str, BoxType],
              products: dict[str, Product], vehicle: Vehicle, distance_km: int, settings: CostSettings,
              one_trip: bool = False, accept_left_out: bool = False, sent: set[tuple[str, int]] = frozenset(),
               typed: Sequence[LoadBoxes] = (), quick: bool = False) -> LoadPlan:
    """Load, verify and price a delivery. There is a price only when everything fits, or when someone accepted
    that some boxes stay behind. `sent` holds (plan id, box index) of boxes that left earlier.
    `quick` skips the search for a steadier load, which changes neither the trips nor the price."""
    every: list[LoadUnit] = [u for n, (plan, stop) in enumerate(sources, 1)
                             for u in units_of(plan, stop, boxes, products, f"P{n}")]
    units = [u for u in every if (u.plan_id, u.box_index) not in sent] + units_typed(typed, boxes)
    started = perf_counter()
    trips, left = load_vehicles(units, vehicle, 1 if one_trip else MAX_TRIPS, 0 if quick else None)
    unit_of = {u.id: u for u in units}
    load = LoadPlan(
        id=load_id, created_at=created_at, vehicle=vehicle, units=units, trips=trips, not_loaded=left,
        distance_km=distance_km, settings=settings, solve_ms=round((perf_counter() - started) * 1000),
        left_out=[LeftOut(unit_id=i, reason=why_left(unit_of[i], vehicle, trips, units)) for i in left],
        partial=bool(accept_left_out and left and trips), sent_before=[u for u in every if u not in units],
        typed=list(typed), box_types=[boxes[i] for i in dict.fromkeys(t.box_type_id for t in typed)],
        notes=explain(units, vehicle, trips, left))
    plans = {plan.id: plan for plan, _ in sources}
    verification = verify_load(load, plans, boxes, products)
    gone = {(u.plan_id, u.box_index) for u in units if u.id not in left}
    loaded = [p.model_copy(update={"boxes": [b for n, b in enumerate(p.boxes) if (p.id, n) in gone]}) for p, _ in sources]
    counted = [boxes[u.box_type_id] for u in units if u.plan_id is None and u.id not in left]
    costs = (cost_of(loaded, boxes, vehicle, len(trips), distance_km, settings, counted)
             if verification.valid else None)
    return load.model_copy(update={"verification": verification, "costs": costs})


def explain(units: list[LoadUnit], vehicle: Vehicle, trips, left: list[str]) -> list[str]:
    """Why the load looks as it does, in plain words. Only facts that can be read from the plan."""
    if not trips:
        return []
    notes = []
    total = sum(u.weight_g for u in units if u.id not in left)
    if len(trips) > 1:
        heavy = -(-total // vehicle.max_load_g)
        notes.append(f"{len(trips)} trips are planned. " + (
            f"The boxes weigh {total / 1000:.1f} kg together and the vehicle may carry {vehicle.max_load_g / 1000:g} kg, "
            f"so the weight alone needs at least {heavy}." if heavy > 1
            else "The weight would be allowed in one trip, but no arrangement was found that holds every box at once."))
    notes.append("Boxes are loaded in walls from the front to the door, so each one can be reached when its turn comes."
                 + (" Boxes for later stops are deeper inside." if len({u.stop for u in units}) > 1 else ""))
    if len({u.group for u in units}) < len(units):
        notes.append("All boxes of one order are in the same trip.")
    if not vehicle.stacking:
        notes.append("Nothing is stacked, because this vehicle is set to one layer.")
    else:
        notes.append("No box carries more weight than it can take.")
    return notes + stability(units, vehicle, trips)


def summarize_study(study: Study) -> StudyReport:
    """Totals over the cases that every method completed, so the methods are compared like for like."""
    usable = [c for c in study.cases if len(c.results) == len(METHODS) and all(r.ok for r in c.results)]
    rows = {m: [next(r for r in c.results if r.method == m) for c in usable] for m in METHODS}
    base = sum(r.costs.total_cents for r in rows["one_per_box"])
    methods = []
    for m, results in rows.items():
        def average(field: str) -> float:
            return round(statistics.mean(getattr(r, field) for r in results), 4) if results else 0

        total = sum(r.costs.total_cents for r in results)
        times = [r.pack_ms for r in results] or [0]
        methods.append(MethodSummary(
            method=m, cases=len(results), boxes=sum(r.boxes for r in results), trips=sum(r.trips for r in results),
            boxes_cents=sum(r.costs.boxes_cents for r in results), total_cents=total,
            space_used=average("space_used"), vehicle_space_used=average("vehicle_space_used"),
            vehicle_weight_used=average("vehicle_weight_used"), median_ms=round(statistics.median(times), 2),
            slowest_ms=max(times), saving_cents=base - total, saving_share=round((base - total) / base, 4) if base else 0))
    return StudyReport(study=study, methods=methods, left_out=len(study.cases) - len(usable))


def new_study(study_id: str, created_at: str, request: StudyRequest, products: list[Product], boxes: list[BoxType],
              vehicle: Vehicle, settings: CostSettings, order: Order | None) -> Study:
    return Study(id=study_id, created_at=created_at, complete=False, request=request, products=products, boxes=boxes,
                 vehicle=vehicle, settings=settings, machine=machine(), code_version=__version__,
                 cases=cases_of(request, products, order), order_name=order.name if order else None)


def _volume(size) -> int:
    x, y, z = size
    return x * y * z
