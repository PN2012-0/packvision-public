"""One benchmark case: the same items and boxes given to CP-SAT and to the heuristic.

Run as `python -m backend.experiments.case FAMILY ITEMS SEED SECONDS`; prints JSON.
A separate process keeps the app responsive and gives each case its own memory reading.
"""
import json
import random
import sys
from collections import Counter
from time import perf_counter

from backend.models import BoxType, Order, PackedBox, PackingPlan, Product
from backend.packing.geometry import to_placements
from backend.packing.selector import cheapest_single, expand, search_boxes
from backend.verifier import verify

FAMILIES = {
    "exact": "pieces cut from one of the boxes, so they fill it completely",
    "mixed": "random items of similar proportions",
    "flat": "random thin items, such as books and trays",
}
BASES = ((400, 300, 250), (300, 300, 300), (600, 400, 200))
EXACT_BOX = "box2"  # the box that "exact" pieces are cut from


def make_case(family: str, count: int, seed: int) -> tuple[Order, dict[str, Product], list[BoxType]]:
    """The same arguments always give the same case."""
    rng = random.Random(f"{family}-{count}-{seed}")
    base = BASES[seed % len(BASES)]
    if family == "exact":
        sizes = _cut(base, count, rng)
        volumes = (0.85, 1, 1.1, 1.3, 1.6)
    else:
        thin = (0.15, 0.4) if family == "flat" else (0.6, 1.5)
        shapes = [(rng.uniform(0.6, 1.5), rng.uniform(0.6, 1.5), rng.uniform(*thin)) for _ in range(count)]
        scale = (0.7 * _volume(base) / sum(map(_volume, shapes))) ** (1 / 3)
        sizes = [tuple(max(1, round(s * scale)) for s in shape) for shape in shapes]
        volumes = tuple(0.7 / fill for fill in (0.97, 0.9, 0.8, 0.7, 0.5))
    boxes = []
    for n, volume in enumerate(volumes, 1):
        inner = tuple(round(s * volume ** (1 / 3)) for s in base)
        boxes.append(BoxType(id=f"box{n}", name=f"Box {n}", inner_mm=inner, outer_mm=inner, tare_g=0,
                             max_load_g=1_000_000, price_cents=100 + 20 * n, stock=1))
    products = {f"p{i}": Product(id=f"p{i}", name=f"p{i}", size_mm=s, weight_g=100)
                for i, s in enumerate(sizes)}
    order = Order(id="order", lines=[{"product_id": p, "quantity": 1} for p in products])
    return order, products, boxes


def _volume(size) -> float:
    return size[0] * size[1] * size[2]


def _cut(box, count: int, rng: random.Random) -> list[tuple[int, ...]]:
    pieces = [box]
    while len(pieces) < count:
        pieces.sort(key=_volume)
        piece = pieces.pop()
        axis = max(range(3), key=lambda a: piece[a])
        cut = round(piece[axis] * rng.uniform(0.35, 0.65))
        pieces += [tuple(part if a == axis else s for a, s in enumerate(piece))
                   for part in (cut, piece[axis] - cut)]
    return pieces


def measure(family: str, count: int, seed: int, seconds: float) -> dict:
    order, products, boxes = make_case(family, count, seed)
    items = expand(order, products)

    started = perf_counter()
    quick = cheapest_single(items, boxes, Counter())
    heuristic_s = perf_counter() - started

    log: list = []
    started = perf_counter()
    found, ruled_out = search_boxes(items, boxes, seconds, log)
    cpsat_s = perf_counter() - started

    for result in (quick, found):
        if result:
            _require_valid(result, order, products, boxes)
            if result[0].id in ruled_out:
                raise RuntimeError(f"{result[0].id} was ruled out but can be filled. Do not trust the proofs.")
    if family == "exact" and EXACT_BOX in ruled_out:
        raise RuntimeError(f"{EXACT_BOX} was ruled out but the pieces fill it. Do not trust the proofs.")

    price = found[0].price_cents if found else None
    quick_price = quick[0].price_cents if quick else None
    if found:
        cheaper = [b for b in boxes if b.price_cents < price]
        outcome = "proven_optimal" if all(b.id in ruled_out for b in cheaper) else "feasible"
    else:
        outcome = "proven_infeasible" if len(ruled_out) == len(boxes) else "timed_out"
    return {
        "outcome": outcome, "cpsat_s": round(cpsat_s, 4), "cpsat_price_cents": price,
        "solver_calls": ", ".join(f"{c.box_id} {c.stage} {c.status}" for c in log),
        "layouts_verified": sum(r is not None for r in (quick, found)),
        "heuristic_s": round(heuristic_s, 4), "heuristic_price_cents": quick_price,
        "comparison": _compare(price, quick_price), "peak_memory_mb": _peak_memory_mb()}


def _compare(cpsat: int | None, heuristic: int | None) -> str:
    if cpsat is None and heuristic is None:
        return "neither"
    if heuristic is None or (cpsat is not None and cpsat < heuristic):
        return "cpsat_cheaper"
    return "same_price" if cpsat == heuristic else "heuristic_cheaper"


def _require_valid(result, order, products, boxes) -> None:
    box, placed = result
    plan = PackingPlan(id="plan", order_id=order.id, method="cpsat",
                       boxes=[PackedBox(box_type_id=box.id, placements=to_placements(placed))])
    checked = verify(plan, order, products, {b.id: b for b in boxes})
    if not checked.valid:
        raise RuntimeError(f"A layout failed independent verification: {checked}")


def _peak_memory_mb() -> float | None:
    """Highest memory use of this whole process, Python and libraries included."""
    if sys.platform == "linux":
        with open("/proc/self/status", encoding="ascii") as f:
            return next((round(int(line.split()[1]) / 1024, 1) for line in f if line.startswith("VmHWM")), None)
    if sys.platform == "darwin":
        import resource
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024 ** 2, 1)
    return None


if __name__ == "__main__":
    name, number, seed_text, limit = sys.argv[1:]
    print(json.dumps(measure(name, int(number), int(seed_text), float(limit))))
