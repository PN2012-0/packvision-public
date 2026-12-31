"""Choose boxes for an order and state honestly what is known about the price.

Cost means the price of the boxes only. Filler, handling and transport come later.
"""
from collections import Counter
from collections.abc import Mapping
from time import perf_counter

from backend.models import (BoxOption, BoxType, Claim, Order, PackedBox, PackingPlan, Product, Recommendation, Shortage,
                            StandardBox)
from backend.packing import cpsat, heuristic
from backend.packing.settle import settle
from backend.packing.geometry import Item, Placed, cannot_hold, fits_alone, make_item, to_placements, volume

# A starting value, not a guarantee. Measure it on the machines you use.
CPSAT_ITEM_LIMIT = 12
MAX_COMBINATIONS = 20_000
MOST_COMPARED = 60  # boxes of one kind tried before giving up
MAX_STOCK = 1_000_000
CARTON_LIMIT_G = 29_000  # usual limit of a single-wall carton: 65 lb

Packed = list[tuple[BoxType, list[Placed]]]


def pack_order(plan_id: str, order: Order, products: Mapping[str, Product],
               boxes: list[BoxType], time_limit_s: float = 10, fragile_apart: bool = False) -> PackingPlan:
    """Return a plan with verification left empty: the caller must have it checked.

    With `fragile_apart`, fragile items get boxes of their own if there are enough boxes for that."""
    items = expand(order, products)
    fragile = [i for i in items if i.fragile]
    if not fragile_apart or not fragile or len(fragile) == len(items):
        return _pack(plan_id, order, items, products, boxes, time_limit_s)
    started = perf_counter()
    first = _pack(plan_id, order, [i for i in items if not i.fragile], products, boxes, time_limit_s / 2, explain=False)
    used = Counter(b.box_type_id for b in first.boxes)
    rest = [b.model_copy(update={"stock": b.stock - used[b.id]}) for b in boxes]
    second = _pack(plan_id, order, fragile, products, rest, time_limit_s / 2, explain=False) if first.boxes else first
    if not first.boxes or not second.boxes:
        shared = _pack(plan_id, order, items, products, boxes, time_limit_s)
        if not shared.boxes:
            return shared
        return shared.model_copy(update={"notes": [
            "Your boxes in stock do not allow a separate box for the fragile items, so they share. Protect them with padding.",
            *shared.notes]})
    price = first.cost_cents + second.cost_cents
    available = sorted((b for b in boxes if b.stock > 0), key=lambda b: (b.price_cents, volume(b), b.id))
    together = _heuristic_choice(items, available)
    notes = ["Fragile items have their own box, away from the other items."]
    if together and _cost(together) < price:
        notes.append(f"Letting them share would cost {_cost(together) / 100:.2f} instead of {price / 100:.2f}.")
    options = compare(items, boxes, products)
    used.update(b.box_type_id for b in second.boxes)
    return first.model_copy(update={
        "boxes": first.boxes + second.boxes, "cost_cents": price, "claim": Claim.FEASIBLE, "notes": notes,
        "fragile_apart": True, "options": _mark(options, used), "method": "cpsat" if "cpsat" in (first.method, second.method) else "heuristic",
        "solve_ms": round((perf_counter() - started) * 1000)})


def _pack(plan_id: str, order: Order, items: list[Item], products: Mapping[str, Product], boxes: list[BoxType],
          time_limit_s: float, explain: bool = True) -> PackingPlan:
    started = perf_counter()
    available = sorted((b for b in boxes if b.stock > 0), key=lambda b: (b.price_cents, volume(b), b.id))

    if not available:
        return PackingPlan(id=plan_id, order_id=order.id, method="heuristic", claim=Claim.PROVEN_INFEASIBLE, boxes=[],
                           notes=["You have no boxes in stock yet. Add the boxes you own first."],
                           shortage=_shortage(items, boxes))

    def plan(packed: Packed, claim: Claim, method: str, notes: list[str]) -> PackingPlan:
        return PackingPlan(
            options=mark(compare(items, boxes, products), packed) if explain else [],
            shortage=[] if packed or not explain else _shortage(items, boxes),
            id=plan_id, order_id=order.id, method=method, claim=claim, notes=notes,
            boxes=[PackedBox(box_type_id=b.id, placements=to_placements(p)) for b, p in packed],
            cost_cents=_cost(packed) if packed else None,
            solve_ms=round((perf_counter() - started) * 1000))

    stuck = [i for i in items if not any(fits_alone(i, b) for b in available)]
    if stuck:
        names = ", ".join(dict.fromkeys(
            f"{products[pid].name}" for pid in (i.id.rsplit("#", 1)[0] for i in stuck)))
        return plan([], Claim.PROVEN_INFEASIBLE, "heuristic",
                    [f"Too large or too heavy for every box in stock: {names}."])

    packed, method = _heuristic_choice(items, available), "heuristic"
    price = _cost(packed) if packed else None
    cheaper = [b for b in available if price is None or b.price_cents < price]
    found, ruled_out = search_boxes(
        items, cheaper, time_limit_s if len(items) <= CPSAT_ITEM_LIMIT else 0)
    improved = None
    if found:
        improved = (f"The exact solver found a cheaper box than the fast heuristic: {found[0].price_cents / 100:.2f} "
                    f"instead of {price / 100:.2f}." if packed
                    else "The exact solver found an arrangement where the fast heuristic found none.")
        packed, method = [found], "cpsat"

    if not packed:
        return plan([], Claim.NOT_FOUND, method,
                    ["No way was found to pack this order with the boxes in stock. Another way may still exist."])

    packed = settle(packed)
    price = _cost(packed)
    undecided = [b for b in available if b.price_cents < price and b.id not in ruled_out]
    notes = [improved] if improved else []
    if len(packed) > 1:
        notes.append(f"The order is split across {len(packed)} boxes.")
    if undecided:
        names = ", ".join(b.name for b in undecided)
        notes.append(f"Not ruled out, though no arrangement was found: {names}.")
        if len(items) > CPSAT_ITEM_LIMIT:
            notes.append(f"The exact search runs only for orders of up to {CPSAT_ITEM_LIMIT} items.")
    elif _combination_might_be_cheaper(items, available, price):
        notes.append("No cheaper single box can hold the order, but a cheaper combination "
                     "of boxes was not ruled out.")
    else:
        return plan(packed, Claim.PROVEN_OPTIMAL, method, notes)
    return plan(packed, Claim.FEASIBLE, method, notes)


def search_boxes(items: list[Item], boxes: list[BoxType], seconds: float,
                 log: list[cpsat.SolverCall] | None = None,
                 ) -> tuple[tuple[BoxType, list[Placed]] | None, set[str]]:
    """Look for the first box, in the order given, that CP-SAT can fill with every item.

    Also returns the ids of boxes that certainly cannot hold the items. With no time, only
    the simple size and weight limits are used.
    """
    ruled_out = {b.id for b in boxes if cannot_hold(items, b)}
    if seconds <= 0:
        return None, ruled_out
    deadline = perf_counter() + seconds
    open_boxes = [b for b in boxes if b.id not in ruled_out]
    for n, box in enumerate(open_boxes):
        # Share the time left between the searches and proofs still to run.
        turns = 2 * (len(open_boxes) - n)
        placed = cpsat.find_layout(items, box, max(0.0, deadline - perf_counter()) / turns, log)
        if placed:
            return (box, placed), ruled_out
        if cpsat.prove_impossible(items, box, max(0.0, deadline - perf_counter()) / (turns - 1), log):
            ruled_out.add(box.id)
    return None, ruled_out


def expand(order: Order, products: Mapping[str, Product]) -> list[Item]:
    """One item per physical unit, numbered product#1, product#2 and so on."""
    counts: Counter[str] = Counter()
    items = []
    for line in order.lines:
        for _ in range(line.quantity):
            counts[line.product_id] += 1
            items.append(make_item(f"{line.product_id}#{counts[line.product_id]}",
                                   products[line.product_id]))
    return items


def compare(items: list[Item], boxes: list[BoxType], products: Mapping[str, Product], owned: bool = True) -> list[BoxOption]:
    """What happens with only one kind of box, for every kind, smallest first. Uses the fast method."""
    found = []
    contents = sum(i.volume for i in items)
    for box in sorted(boxes, key=lambda b: (volume(b), b.id)):
        def option(status: str, count: int, reason: str) -> BoxOption:
            return BoxOption(box_type_id=box.id, status=status, count=count, reason=reason,
                             in_stock=box.stock if owned else None,
                             space_used=round(contents / (count * volume(box)), 4) if count else 0,
                             cost_cents=count * box.price_cents if count and owned else None)

        misfit = next((i for i in items if not fits_alone(i, box)), None)
        if misfit:
            name = products[misfit.id.rsplit("#", 1)[0]].name
            why = "is too heavy for it" if misfit.weight > box.max_load_g else "does not fit in it"
            found.append(option("too_small", 0, f"{name} {why}."))
            continue
        if not cannot_hold(items, box) and heuristic.pack_all(items, box):
            found.append(option("fits", 1, "Holds the whole order."))
            continue
        rest, count = items, 0
        while rest and count < MOST_COMPARED:
            placed = {p.item.id for p in heuristic.pack_most(rest, box)}
            if not placed:
                break
            rest, count = [i for i in rest if i.id not in placed], count + 1
        if rest:
            found.append(option("not_found", 0, f"The order would need more than {count} of these."))
        else:
            heavy = sum(i.weight for i in items) > box.max_load_g
            found.append(option("several", count, f"{count} are needed: "
                                + ("the order is too heavy for one." if heavy else "the order does not fit in one.")))
    return found


def mark(options: list[BoxOption], packed: Packed) -> list[BoxOption]:
    return _mark(options, Counter(b.id for b, _ in packed))


def _mark(options: list[BoxOption], used: Counter) -> list[BoxOption]:
    return [o.model_copy(update={"chosen": True, "count": used[o.box_type_id]} if len(used) > 1 and used[o.box_type_id]
                         else {"chosen": bool(used[o.box_type_id])}) for o in options]


def recommend(order: Order, products: Mapping[str, Product], standard: list[StandardBox],
              seconds: float = 3) -> Recommendation:
    """The smallest standard carton that holds the order, or the fewest cartons of one size."""
    items = expand(order, products)
    cartons = [BoxType(id=s.id, name=s.name, inner_mm=s.inner_mm, outer_mm=s.inner_mm, tare_g=0,
                       max_load_g=CARTON_LIMIT_G, price_cents=0, stock=MAX_STOCK) for s in standard]
    options = compare(items, cartons, products, owned=False)
    by_id = {b.id: b for b in cartons}
    works = [o for o in options if o.count]

    def answer(message: str, packed: Packed = ()) -> Recommendation:
        packed = settle(packed)
        chosen = packed[0][0].id if packed else None
        return Recommendation(
            order_id=order.id, boxes=standard, message=message, count=len(packed), products=list(products.values()),
            chosen=next((s for s in standard if s.id == chosen), None),
            options=[o.model_copy(update={"chosen": o.box_type_id == chosen}) for o in options],
            packed=[PackedBox(box_type_id=b.id, placements=to_placements(p)) for b, p in packed])

    if not works:
        return answer("No standard carton fits this order. " + options[-1].reason + " You need a special box.")
    best = min(works, key=lambda o: (o.count, volume(by_id[o.box_type_id])))
    box = by_id[best.box_type_id]
    if best.count == 1:
        packed = [(box, heuristic.pack_all(items, box))]
        if len(items) <= CPSAT_ITEM_LIMIT:  # the slower exact search may still fill a smaller carton
            smaller = [b for b in sorted(cartons, key=volume) if volume(b) < volume(box)]
            found, _ = search_boxes(items, smaller, seconds)
            if found:
                packed = [found]
                options = [o.model_copy(update={"status": "fits", "count": 1, "reason": "Holds the whole order.",
                                                "space_used": round(sum(i.volume for i in items) / volume(found[0]), 4)})
                           if o.box_type_id == found[0].id else o for o in options]
        return answer(f"{packed[0][0].name} is the smallest standard carton found that holds the whole order.", packed)
    packed, rest = [], items
    while rest:
        placed = heuristic.pack_most(rest, box)
        packed.append((box, placed))
        done = {p.item.id for p in placed}
        rest = [i for i in rest if i.id not in done]
    return answer(f"No standard carton holds the whole order. {len(packed)} × {box.name} is the smallest number of "
                  "cartons found when all have the same size.", packed)


def _shortage(items: list[Item], boxes: list[BoxType]) -> list[Shortage]:
    """Which boxes would have to be bought: packs the order as if every kind were unlimited."""
    plenty = [b.model_copy(update={"stock": MAX_STOCK}) for b in sorted(boxes, key=lambda b: (b.price_cents, volume(b), b.id))]
    if not all(any(fits_alone(i, b) for b in plenty) for i in items):
        return []
    stock = {b.id: b.stock for b in boxes}
    used = Counter(b.id for b, _ in _heuristic_choice(items, plenty))
    return [Shortage(box_type_id=i, needed=n, in_stock=stock[i]) for i, n in used.items() if n > stock[i]]


def _cost(packed: Packed) -> int:
    return sum(box.price_cents for box, _ in packed)


def _heuristic_choice(items: list[Item], available: list[BoxType]) -> Packed:
    """Cheapest of: one box, or filling boxes of each type and finishing with the cheapest that fits."""
    options = []
    single = cheapest_single(items, available, Counter())
    if single:
        options.append([single])
    for main in available:
        limit = _cost([single]) if single else None
        split = _split(items, available, main, limit)
        if split:
            options.append(split)
    return min(options, key=lambda p: (_cost(p), len(p)), default=[])


def cheapest_single(items: list[Item], available: list[BoxType],
                    used: Counter) -> tuple[BoxType, list[Placed]] | None:
    """The first box, in the order given, that the heuristic can fill with every item."""
    for box in available:
        if used[box.id] < box.stock and not cannot_hold(items, box):
            placed = heuristic.pack_all(items, box)
            if placed:
                return box, placed
    return None


def _split(items: list[Item], available: list[BoxType], main: BoxType, limit: int | None) -> Packed | None:
    """Fill `main` boxes, then finish in the cheapest box that takes the rest.

    Gives up once the cost can no longer beat `limit`.
    """
    packed: Packed = []
    used: Counter = Counter()
    rest = items
    while rest:
        if packed:
            last = cheapest_single(rest, available, used)
            if last:
                packed.append(last)
                break
        box = main
        if used[box.id] >= box.stock or not any(fits_alone(i, box) for i in rest):
            # The main box cannot take what is left, so use the largest box that can.
            usable = [b for b in available if used[b.id] < b.stock and any(fits_alone(i, b) for i in rest)]
            if not usable:
                return None
            box = max(usable, key=volume)
        placed = heuristic.pack_most(rest, box)
        if not placed:
            return None
        packed.append((box, placed))
        used[box.id] += 1
        if limit is not None and _cost(packed) >= limit:
            return None
        done = {p.item.id for p in placed}
        rest = [i for i in rest if i.id not in done]
    return packed


def _combination_might_be_cheaper(items: list[Item], available: list[BoxType], price: int) -> bool:
    """False only if every cheaper set of two or more boxes is too small or too weak in total."""
    need_volume = sum(i.volume for i in items)
    need_weight = sum(i.weight for i in items)
    if len(items) < 2:
        return False  # one item needs one box, and single boxes are handled separately
    # (next box type, boxes used, money, volume, weight)
    stack = [(0, 0, 0, 0, 0)]
    for _ in range(MAX_COMBINATIONS):
        if not stack:
            return False
        k, count, cost, space, load = stack.pop()
        if count >= 2 and space >= need_volume and load >= need_weight:
            return True
        if k == len(available) or count >= len(items):
            continue
        box = available[k]
        most = min(box.stock, len(items) - count)
        if box.price_cents:
            most = min(most, (price - 1 - cost) // box.price_cents)
        stack += [(k + 1, count + n, cost + n * box.price_cents, space + n * volume(box),
                   load + n * box.max_load_g) for n in range(most + 1)]
    return True  # too many combinations to check
