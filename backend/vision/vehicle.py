"""Compare a photo taken from the vehicle's door with the loading plan.

Seen from the door, a vehicle is a box lying on its side with its opening towards the camera. So the plan is
turned: x is across from the left wall, y is up and z runs from the front wall to the door. After that the same
analysis as for a packed box applies, with its limits: hidden boxes stay unknown and depth is only a rough guess.
"""
import numpy as np

from backend.models import (BoxType, LoadPlan, LoadScan, LoadScanItem, LoadScanSetup, PackedBox, PackingPlan, Placement,
                            ScanItem, ScanSetup, SimulatedChange)
from backend.vision.scan import ERRORS, analyze
from backend.vision.setup import FIRST_ITEM_ID, label_for
from backend.vision.simulate import Shot, SimulationError, render

DISTANCE_ERROR = 0.03  # a tape measurement of about two metres
SAME = {"It is next to the box, not in it.": "It stands outside the vehicle.",
        "The side of the box hides its marker from this angle.": "The side of the vehicle hides its label from this angle.",
        "Its place is outside the photo.": "Its place is outside the photo."}


def turned(p: Placement) -> Placement:
    (x, y, z), (dx, dy, dz), o = p.position_mm, p.size_mm, p.orientation
    return p.model_copy(update={"position_mm": (y, z, x), "size_mm": (dy, dz, dx), "orientation": o[1] + o[2] + o[0]})


def view_of(load: LoadPlan, trip: int, setup: LoadScanSetup) -> tuple[PackingPlan, BoxType, ScanSetup]:
    """The trip, the vehicle and the markers in the form that the box analysis uses."""
    number = marker_numbers(load)
    placements = [turned(p) for p in load.trips[trip].placements]
    length, width, height = load.vehicle.inner_mm
    inner = (width, height, length)
    plan = PackingPlan(id=load.id, method="sample", boxes=[PackedBox(box_type_id="vehicle", placements=placements)])
    box = BoxType(id="vehicle", name="vehicle", inner_mm=inner, outer_mm=inner, tare_g=0, max_load_g=1, price_cents=0, stock=1)
    return plan, box, ScanSetup(
        id=load.id, marker_mm=setup.marker_mm, corner_gap_mm=setup.corner_gap_mm, camera_height_mm=setup.camera_mm,
        tolerance_mm=setup.tolerance_mm, camera_error=DISTANCE_ERROR,
        markers=[label_for(number[p.item_id], p) for p in placements])


def marker_numbers(load: LoadPlan) -> dict[str, int]:
    return {u.id: FIRST_ITEM_ID + n for n, u in enumerate(load.units)}


def check_photo(image: np.ndarray, load: LoadPlan, trip: int, layer: int, setup: LoadScanSetup, names: dict[str, str],
                scan_id: str, created_at: str, source: str) -> LoadScan:
    """Raises CalibrationError when the door cannot be located in the photo."""
    plan, box, view = view_of(load, trip, setup)
    stages = load.trips[trip].layers
    report = analyze(image, view, plan, 0, box, layer, {}, scan_id, created_at, source, stages)
    elsewhere = {i for n, t in enumerate(load.trips) if n != trip for p in t.placements for i in [p.item_id]}
    owner = {n: i for i, n in marker_numbers(load).items()}
    now = set(stages[layer])
    items = []
    for i in report.items:
        unit = i.item_id
        if i.status == "unexpected" and owner.get(i.marker_id) in names:
            unit = owner[i.marker_id]
        items.append(_reworded(i, unit, names.get(unit, f"Marker {i.marker_id}"), unit in elsewhere))
    # A box of a later layer is fine when it already stands in its own place.
    later = {i for stage in stages[layer + 1:] for i in stage}
    for n, i in enumerate(items):
        if i.unit_id in later and i.status != "correct":
            items[n] = i.model_copy(update={"status": "unexpected", "detail": "It belongs to a later layer. Take it out for now."})
    wrong = [i for i in items if i.status in ERRORS]
    unsure = [i for i in items if i.unit_id in now and i.status not in ("correct", *ERRORS)]
    count = len(now)
    if wrong:
        status, message = "errors", f"{len(wrong)} box{'es' if len(wrong) > 1 else ''} to correct before you continue."
    elif unsure:
        status = "uncertain"
        message = (f"{len(unsure)} of {count} box{'es' if count > 1 else ''} in this layer could not be confirmed."
                   f" Check by eye or take another photo.")
    else:
        status, message = "matches", "The box of this layer was seen in the right place." if count == 1 else f"All {count} boxes of this layer were seen in the right place."
    warnings = [w.replace("above the box opening. Items", "in front of the door. Boxes").replace("corner marker", "door marker")
                for w in report.warnings]
    return LoadScan(id=scan_id, load_id=load.id, trip=trip, layer=layer, created_at=created_at, source=source,
                    status=status, message=message, items=items, warnings=warnings)


def _reworded(i: ScanItem, unit: str, name: str, other_trip: bool) -> LoadScanItem:
    status, detail = i.status, SAME.get(i.detail, i.detail)
    if status == "wrong_level_suspected":
        status, detail = "uncertain", "It may stand deeper or closer to the door than planned. A photo cannot measure depth well."
    elif status == "misplaced":
        dy, dz = i.seen_mm[0] - i.expected_mm[0], i.seen_mm[1] - i.expected_mm[1]
        parts = [f"{abs(d):.0f} mm too {word}" for d, word in ((dy, "far right" if dy > 0 else "far left"),
                                                              (dz, "high" if dz > 0 else "low")) if abs(d) > 20]
        detail = f"It is about {' and '.join(parts)}, give or take {i.uncertainty_mm:.0f} mm."
    elif status == "wrong_orientation":
        detail = "It is not turned as planned. The label must be upright and face the door."
    elif status == "uncertain" and i.offset_mm is not None:
        detail = f"It seems {i.offset_mm:.0f} mm away from its place, but this photo is only exact to {i.uncertainty_mm:.0f} mm."
    elif status == "missing" and "clear view" in detail:
        detail = "Its place is in clear view, but its label is not there. If the box is there, turn its label to the door."
    elif status == "unexpected":
        detail = "It belongs to another trip." if other_trip else "It is not part of this load."
    return LoadScanItem(unit_id=unit, name=name, status=status, detail=detail, seen_mm=i.seen_mm,
                        uncertainty_mm=i.uncertainty_mm, marker_id=i.marker_id)


def simulated_photo(load: LoadPlan, trip: int, layer: int, setup: LoadScanSetup, changes: list[SimulatedChange]) -> np.ndarray:
    """A computer-drawn photo for tests and training. It goes through the same analysis as a real one."""
    plan, box, view = view_of(load, trip, setup)
    loaded = {i for stage in load.trips[trip].layers[:layer + 1] for i in stage}
    change = {c.item_id: c.change for c in changes}
    if set(change) - loaded:
        raise SimulationError("Choose boxes that are already loaded at this layer.")
    there = []
    every = [p for p in plan.boxes[0].placements if p.item_id in loaded]
    for p in every:
        kind = change.get(p.item_id)
        if kind == "missing":
            continue
        if kind in ("moved", "turned"):
            p = _aside(p, [q for q in every if q is not p and change.get(q.item_id) != "missing"], box, 2 * setup.tolerance_mm)
        there.append(p)
    width = box.inner_mm[0] + 2 * (setup.corner_gap_mm + setup.marker_mm) + 60
    height = box.inner_mm[1] + 2 * (setup.corner_gap_mm + setup.marker_mm) + 60
    shot = Shot(width=2400, height=1800, above_rim_mm=setup.camera_mm, tilt_deg=1.5,
                focal=round(setup.camera_mm / max(width, height * 4 / 3), 2))
    return render(view, box, there, changes, {p.item_id: "#c9a26b" for p in there}, shot)[0]


def _aside(p: Placement, others: list[Placement], box: BoxType, least: int) -> Placement:
    """The nearest free place on the floor or on another box, at the same depth."""
    options = []
    for floor in {0, *(q.position_mm[1] + q.size_mm[1] for q in others)}:
        for x in range(0, box.inner_mm[0] - p.size_mm[0] + 1, 10):
            q = p.model_copy(update={"position_mm": (x, floor, p.position_mm[2])})
            away = abs(x - p.position_mm[0]) + abs(floor - p.position_mm[1])
            held = floor == 0 or any(o.position_mm[1] + o.size_mm[1] == floor and _shared(q, o, 2) > 0
                                     and o.position_mm[0] < x + p.size_mm[0] / 2 < o.position_mm[0] + o.size_mm[0] for o in others)
            if away >= least and held and floor + p.size_mm[1] <= box.inner_mm[1] \
                    and all(min(_shared(q, o, a) for a in range(3)) <= 0 for o in others):
                options.append((away, x, floor, q))
    if not options:
        raise SimulationError("There is no free space to put this box somewhere else.")
    return min(options, key=lambda o: o[:3])[3]


def _shared(a: Placement, b: Placement, axis: int) -> int:
    return (min(a.position_mm[axis] + a.size_mm[axis], b.position_mm[axis] + b.size_mm[axis])
            - max(a.position_mm[axis], b.position_mm[axis]))
