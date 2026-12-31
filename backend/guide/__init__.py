"""Step-by-step instructions, written only from saved positions. Must not import FastAPI or the database."""
from collections.abc import Mapping

from backend.models import BoxType, Guide, GuideLayer, GuideStep, LoadPlan, PackedBox, Placement, Product, Progress
from backend.vision.setup import layers

HEAVY_G = 23_000
SIDE = {"l": "length", "w": "width", "h": "height"}
UP = {"h": "Upright", "w": "Laid on its long side", "l": "Standing on its end"}


def kg(grams: int) -> str:
    return f"{grams / 1000:g} kg" if grams % 100 == 0 else f"{grams / 1000:.2f} kg"


def _n(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def unit_names(load: LoadPlan, box_names: Mapping[str, str]) -> dict[str, str]:
    """What workers call each box of a load."""
    return {u.id: f"Box {n} ({box_names.get(u.box_type_id, 'box')})" for n, u in enumerate(load.units, 1)}


def item_names(placements: list[Placement], products: Mapping[str, Product]) -> dict[str, str]:
    units = {p.item_id: p.item_id.rsplit("#", 1) for p in placements}
    return {i: f"{products[product].name} ({unit})" for i, (product, unit) in units.items()}


def _shared(a: Placement, b: Placement, axis: int) -> int:
    return (min(a.position_mm[axis] + a.size_mm[axis], b.position_mm[axis] + b.size_mm[axis])
            - max(a.position_mm[axis], b.position_mm[axis]))


def _under(p: Placement, every: list[Placement], names: Mapping[str, str], floor: str) -> str:
    if p.position_mm[2] == 0:
        return f"on the {floor}"
    below = [names[q.item_id] for q in every if q.position_mm[2] + q.size_mm[2] == p.position_mm[2]
             and _shared(p, q, 0) > 0 and _shared(p, q, 1) > 0]
    return "on top of " + (", ".join(below[:3]) + (f" and {len(below) - 3} more" if len(below) > 3 else ""))


def _from(mm: int, wall: str) -> str:
    return f"against the {wall}" if mm == 0 else f"{mm} mm from the {wall}"


def _limit(on_top: int | None) -> str:
    return "" if on_top is None else "Put nothing on top." if on_top == 0 else f"At most {on_top / 1000:.0f} kg on top."


def box_guide(number: int, count: int, packed: PackedBox, box: BoxType, products: Mapping[str, Product],
              progress: Progress | None) -> Guide:
    names = item_names(packed.placements, products)
    done = {d.layer: d for d in progress.done} if progress else {}
    at = {p.item_id: p for p in packed.placements}
    stages = layers(packed.placements)
    found = []
    for s in stages:
        steps = []
        for p in (at[i] for i in s.item_ids):
            product = products[p.item_id.rsplit("#", 1)[0]]
            warning = [product.fragile and "Fragile: protect it with padding.",
                       product.keep_upright and "Keep upright.", product.weight_g > HEAVY_G and "Heavy: lift it with two people."]
            steps.append(GuideStep(
                number=p.step, item_id=p.item_id, name=names[p.item_id], size_mm=p.size_mm, position_mm=p.position_mm,
                orientation=p.orientation,
                where=f"{_from(p.position_mm[0], 'left side')}, {_from(p.position_mm[1], 'front side')}, "
                      f"{_under(p, packed.placements, names, 'bottom')}",
                turn=f"{UP[p.orientation[2]]}, its {SIDE[p.orientation[0]]} along the length of the box",
                warning=" ".join(w for w in warning if w)))
        top = max(p.position_mm[2] + p.size_mm[2] for p in (at[i] for i in s.item_ids))
        check = [f"{len(steps)} item{'s' if len(steps) > 1 else ''} placed in this layer.",
                 f"Nothing sticks out higher than {top} mm from the bottom."]
        if any("Fragile" in x.warning for x in steps):
            check.append("Every fragile item has padding around it.")
        found.append(GuideLayer(index=s.index, title=f"Layer {s.index + 1} of {len(stages)}", steps=steps, check=check,
                                done=done.get(s.index)))
    contents = sum(products[p.item_id.rsplit("#", 1)[0]].weight_g for p in packed.placements)
    return Guide(
        kind="box", title=f"Pack box {number} of {count}: {box.name}", inner_mm=box.inner_mm, layers=found,
        prepare=[f"Take one {box.name}, {' × '.join(map(str, box.inner_mm))} mm inside. Close and tape the bottom.",
                 "Put it in front of you with a long side facing you. That side is the front.",
                 f"Get the {_n(len(packed.placements), 'item', 'items')} ready, {kg(contents)} in total."],
        finish=["Fill the empty spaces so nothing can slide.", "Close and tape the box.",
                f"Write “Box {number}” on it. It should weigh about {kg(contents + box.tare_g)}."],
        colors={i: products[i.rsplit("#", 1)[0]].color for i in at},
        shapes={i: products[i.rsplit("#", 1)[0]].shape for i in at})


def trip_guide(load: LoadPlan, trip: int, box_names: Mapping[str, str], order_of: Mapping[str, str],
               progress: Progress | None) -> Guide:
    """`order_of` maps plan ids to order names."""
    names = unit_names(load, box_names)
    units = {u.id: u for u in load.units}
    order = {u.id: u.plan_id or u.order_name.strip().casefold() for u in load.units}  # one colour each
    orders = list(dict.fromkeys(order.values()))
    t = load.trips[trip]
    done = {d.layer: d for d in progress.done} if progress else {}
    at = {p.item_id: p for p in t.placements}
    found = []
    for n, stage in enumerate(t.layers):
        steps = []
        for p in (at[i] for i in stage):
            u = units[p.item_id]
            warning = [_limit(0) if not load.vehicle.stacking else u.fragile and f"Fragile inside. {_limit(u.max_on_top_g)}".strip(), u.weight_g > HEAVY_G and f"Heavy: {kg(u.weight_g)}. Lift it with two people."]
            steps.append(GuideStep(
                number=p.step, item_id=p.item_id, name=", ".join(x for x in (names[p.item_id], order_of.get(u.plan_id) or u.order_name, f"stop {u.stop}") if x),
                size_mm=p.size_mm, position_mm=p.position_mm,
                orientation=p.orientation,
                where=f"{_from(p.position_mm[0], 'front wall')}, {_from(p.position_mm[1], 'left wall')}, "
                      f"{_under(p, t.placements, names, 'floor')}",
                turn="Upright, length " + ("from front to door" if p.orientation[0] == "l" else "across the vehicle"),
                warning=" ".join(w for w in warning if w)))
        deep = max(p.position_mm[0] + p.size_mm[0] for p in (at[i] for i in stage))
        found.append(GuideLayer(
            index=n, title=f"Layer {n + 1} of {len(t.layers)}", steps=steps, done=done.get(n),
            check=[f"{len(steps)} box{'es' if len(steps) > 1 else ''} placed in this layer.",
                   f"No box stands closer to the door than {deep} mm from the front wall.",
                   "Every label is upright and faces the door."]))
    weight = sum(units[p.item_id].weight_g for p in t.placements)
    stops = sorted({units[p.item_id].stop for p in t.placements})
    v = load.vehicle
    top = f" Do not load higher than {v.max_height_mm} mm." if v.max_height_mm else ""
    return Guide(
        kind="vehicle", title=f"Load {v.name}" + (f", trip {trip + 1} of {len(load.trips)}" if len(load.trips) > 1 else ""),
        inner_mm=v.inner_mm, layers=found,
        prepare=[f"Empty and sweep {v.name}{f' ({v.code})' if v.code else ''}. The loading space must be "
                 f"{' × '.join(map(str, v.inner_mm))} mm.",
                 f"Get {_n(len(t.placements), 'box', 'boxes')} ready, {kg(weight)} in total. The limit is {kg(v.max_load_g)}.{top}",
                 "Stand at the door and look in: left and right are as you see them. Start at the front wall.",
                 *([f"Boxes for stop {stops[-1]} come out last, so they go deepest."] if len(stops) > 1 else [])],
        finish=["Secure the load with straps or bars.", "Compare the number of boxes with this list, then close the door."],
        orders={i: orders.index(order[i]) for i in at})
