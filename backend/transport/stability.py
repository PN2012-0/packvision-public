"""Advice about how steady a load stands. It uses the figures in `packing/steady.py`.

This is advice, not a rule: a plan is not rejected for it.
"""
from collections.abc import Sequence

from backend.models import LoadUnit, Vehicle, VehicleLoad
from backend.packing.steady import Steady

OFF_CENTRE = 0.1  # share of the width


def stability(units: Sequence[LoadUnit], vehicle: Vehicle, trips: Sequence[VehicleLoad]) -> list[str]:
    weight_of = {u.id: u.weight_g for u in units}
    loads = [Steady.of([(p.position_mm, p.size_mm, weight_of[p.item_id]) for p in t.placements], vehicle.inner_mm[1]) for t in trips]
    notes = []
    if any(load.stacked.any() for load in loads):
        if not any(load.hangs_over.any() for load in loads):
            notes.append("Every stacked box stands fully on what is below it.")
    elif vehicle.stacking:
        notes.append("Everything stands on the floor, so nothing has to be stacked.")
    for n, load in enumerate(loads, 1):
        where = f"Trip {n}: " if len(loads) > 1 else ""
        over, loose, lifts = (int(found.sum()) for found in (load.hangs_over, load.tips | load.slides, load.hard_lifts))
        if over:
            notes.append(f"{where}{_boxes(over)} partly over the edge of what is below, because this load is very full. "
                         "Another trip or a larger vehicle may avoid that.")
        if loose:
            notes.append(f"{where}{loose} box{'es' if loose > 1 else ''} could tip or slide in hard braking or a sharp bend. "
                         "Secure the load with straps.")
        if lifts:
            notes.append(f"{where}{lifts} heavy box{'es have' if lifts > 1 else ' has'} to be lifted above 1.2 m. "
                         "Do that with two people.")
        side = load.off_centre() if len(load.low) else 0
        if abs(side) > OFF_CENTRE and load.weight.sum() > vehicle.max_load_g / 10:  # a light load hardly matters
            notes.append(f"{where}The {'right' if side > 0 else 'left'} side is heavier: the weight is centred "
                         f"{abs(side) * vehicle.inner_mm[1] / 10:.0f} cm from the middle.")
    return notes


def _boxes(count: int) -> str:
    return f"{count} boxes stand" if count > 1 else "1 box stands"
